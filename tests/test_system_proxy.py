import os
import tempfile
import unittest

from constants import LOCAL_HTTP_PORT, LOCAL_PROXY_HOST
from system_proxy import (
    OLD_CLIENT_OVERRIDE,
    MemoryProxyStore,
    ProxyInUse,
    ProxySessionLock,
    begin_session,
    clear_leaked_local_proxy,
    guard_command,
    is_our_pac_url,
    lock_path_for,
    restore_backup_if_present,
    startup_housekeeping,
)


def _user_proxy():
    return {
        "ProxyEnable": 1,
        "ProxyServer": "proxy.example:8080",
        "ProxyOverride": "<local>",
        "AutoConfigURL": "http://proxy.example/wpad.dat",
    }


class SystemProxyTests(unittest.TestCase):
    def test_session_restores_the_previous_settings(self):
        store = MemoryProxyStore(_user_proxy())
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_session(
                store,
                backup,
                lock_path_for(backup),
                "http://127.0.0.1:10810/proxy.pac?v=abc",
                4242,
            )
            try:
                current = store.read()
                self.assertEqual(current["ProxyEnable"], 0)
                self.assertIsNone(current["ProxyServer"])
                self.assertIsNone(current["ProxyOverride"])
                self.assertEqual(current["AutoConfigURL"], "http://127.0.0.1:10810/proxy.pac?v=abc")
                self.assertTrue(os.path.isfile(backup))
                self.assertGreater(store.notifications, 0)
            finally:
                session.close(store)
            self.assertEqual(store.read(), _user_proxy())
            self.assertFalse(os.path.exists(backup))
            again = ProxySessionLock(lock_path_for(backup))
            self.assertTrue(again.acquire(blocking=False))
            again.release()

    def test_failed_restore_keeps_the_backup_for_the_next_session(self):
        class FlakyStore(MemoryProxyStore):
            def __init__(self):
                super().__init__(_user_proxy())
                self.fail = False

            def apply(self, changes):
                if self.fail:
                    raise OSError("registry")
                super().apply(changes)

        store = FlakyStore()
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 5)
            store.fail = True
            with self.assertRaises(OSError):
                session.close(store)
            self.assertTrue(os.path.exists(backup))
            store.fail = False
            again = begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 6)
            try:
                self.assertEqual(again.snapshot, _user_proxy())
                self.assertEqual(store.read()["AutoConfigURL"], "http://127.0.0.1:1/proxy.pac")
            finally:
                again.close(store)
            self.assertEqual(store.read(), _user_proxy())

    def test_second_session_is_rejected_while_the_lock_is_held(self):
        store = MemoryProxyStore(_user_proxy())
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 1)
            try:
                with self.assertRaises(ProxyInUse):
                    begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 2)
            finally:
                session.close(store)

    def test_startup_restores_a_dead_session_and_kills_only_our_core(self):
        store = MemoryProxyStore(_user_proxy())
        killed = []
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            pid_path = os.path.join(directory, "xwarp-core.pid")
            session = begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 77)
            session.lock.release()
            with open(pid_path, "w", encoding="utf-8") as handle:
                handle.write("77")
            restored = startup_housekeeping(
                store,
                backup,
                lock_path_for(backup),
                killed.append,
                LOCAL_PROXY_HOST,
                LOCAL_HTTP_PORT,
                pid_path,
            )
            self.assertTrue(restored)
            self.assertEqual(store.read(), _user_proxy())
            self.assertFalse(os.path.exists(backup))
            self.assertIn(77, killed)
            self.assertFalse(os.path.exists(pid_path))

    def test_startup_leaves_a_live_session_alone(self):
        store = MemoryProxyStore(_user_proxy())
        killed = []
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 9)
            try:
                restored = startup_housekeeping(
                    store,
                    backup,
                    lock_path_for(backup),
                    killed.append,
                    LOCAL_PROXY_HOST,
                    LOCAL_HTTP_PORT,
                    os.path.join(directory, "xwarp-core.pid"),
                )
                self.assertFalse(restored)
                self.assertEqual(killed, [])
                self.assertEqual(store.read()["AutoConfigURL"], "http://127.0.0.1:1/proxy.pac")
                self.assertTrue(os.path.exists(backup))
            finally:
                session.close(store)

    def test_owner_mismatch_does_not_restore(self):
        store = MemoryProxyStore(_user_proxy())
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_session(store, backup, lock_path_for(backup), "http://127.0.0.1:1/proxy.pac", 3)
            session.lock.release()
            try:
                self.assertFalse(restore_backup_if_present(backup, store, 999999, None))
                self.assertNotEqual(store.read(), _user_proxy())
                self.assertTrue(os.path.exists(backup))
            finally:
                session.close(store)

    def test_disabled_leftover_proxy_server_is_cleared(self):
        store = MemoryProxyStore({
            "ProxyEnable": 0,
            "ProxyServer": "127.0.0.1:10809",
            "ProxyOverride": "<local>",
            "AutoConfigURL": None,
        })
        self.assertTrue(clear_leaked_local_proxy(store, LOCAL_PROXY_HOST, LOCAL_HTTP_PORT))
        current = store.read()
        self.assertEqual(current["ProxyEnable"], 0)
        self.assertIsNone(current["ProxyServer"])
        self.assertEqual(current["ProxyOverride"], "<local>")

    def test_old_manual_proxy_leak_is_cleared(self):
        store = MemoryProxyStore({
            "ProxyEnable": 1,
            "ProxyServer": "127.0.0.1:10809",
            "ProxyOverride": OLD_CLIENT_OVERRIDE,
            "AutoConfigURL": None,
        })
        self.assertTrue(clear_leaked_local_proxy(store, LOCAL_PROXY_HOST, LOCAL_HTTP_PORT))
        current = store.read()
        self.assertEqual(current["ProxyEnable"], 0)
        self.assertIsNone(current["ProxyServer"])
        self.assertIsNone(current["ProxyOverride"])

    def test_user_proxy_is_not_cleared_when_removing_our_pac(self):
        store = MemoryProxyStore({
            "ProxyEnable": 1,
            "ProxyServer": "proxy.example:8080",
            "ProxyOverride": "<local>",
            "AutoConfigURL": "http://127.0.0.1:10810/proxy.pac?v=abc",
        })
        self.assertTrue(clear_leaked_local_proxy(store, LOCAL_PROXY_HOST, LOCAL_HTTP_PORT))
        current = store.read()
        self.assertEqual(current["ProxyEnable"], 1)
        self.assertEqual(current["ProxyServer"], "proxy.example:8080")
        self.assertEqual(current["ProxyOverride"], "<local>")
        self.assertIsNone(current["AutoConfigURL"])

    def test_foreign_pac_is_not_ours(self):
        self.assertTrue(is_our_pac_url("http://127.0.0.1:10810/proxy.pac?v=abc"))
        self.assertFalse(is_our_pac_url("http://proxy.example/proxy.pac"))
        self.assertFalse(is_our_pac_url("http://127.0.0.1:10810/other.pac"))

    def test_guard_command_has_no_key_material(self):
        command = guard_command(12, os.path.join(tempfile.gettempdir(), "proxy_backup.json"))
        self.assertIn("--restore-proxy-on-exit", command)
        blob = " ".join(command)
        self.assertNotIn("XWARP://", blob)
        self.assertNotIn("hy2://", blob)


if __name__ == "__main__":
    unittest.main()
