import json
import os
import tempfile
import unittest

from constants import LOCAL_HTTP_PORT, LOCAL_PROXY_HOST
from system_proxy import (
    OLD_CLIENT_OVERRIDE,
    MemoryProxyStore,
    ProxyInUse,
    ProxySessionLock,
    begin_process_session,
    clear_leaked_local_proxy,
    guard_command,
    is_our_pac_url,
    lock_path_for,
    restore_backup_if_present,
    startup_housekeeping,
    write_json_atomic,
)


def _user_proxy():
    return {
        "ProxyEnable": 1,
        "ProxyServer": "proxy.example:8080",
        "ProxyOverride": "<local>",
        "AutoConfigURL": "http://proxy.example/wpad.dat",
    }


class SystemProxyTests(unittest.TestCase):
    def test_tun_session_does_not_enable_a_system_proxy(self):
        store = MemoryProxyStore(_user_proxy())
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_process_session(
                backup,
                lock_path_for(backup),
                [{"pid": 10, "image": "xwarp-core.exe"}, {"pid": 11, "image": "sing-box.exe"}],
                store=store,
            )
            try:
                self.assertEqual(store.read(), _user_proxy())
                with open(backup, encoding="utf-8") as handle:
                    saved = json.load(handle)
                self.assertNotIn("settings", saved)
                self.assertEqual(saved["processes"][1]["image"], "sing-box.exe")
            finally:
                session.close(store)
            self.assertEqual(store.read(), _user_proxy())
            self.assertFalse(os.path.exists(backup))

    def test_second_session_is_rejected_while_the_lock_is_held(self):
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_process_session(backup, lock_path_for(backup), [{"pid": 1, "image": "xwarp-core.exe"}])
            try:
                with self.assertRaises(ProxyInUse):
                    begin_process_session(backup, lock_path_for(backup), [{"pid": 2, "image": "sing-box.exe"}])
            finally:
                session.close()

    def test_startup_stops_a_dead_sessions_processes(self):
        store = MemoryProxyStore()
        killed = []
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_process_session(backup, lock_path_for(backup), [
                {"pid": 77, "image": "xwarp-core.exe"},
                {"pid": 78, "image": "sing-box.exe"},
            ])
            session.lock.release()
            restored = startup_housekeeping(
                store,
                backup,
                lock_path_for(backup),
                lambda pid, image=None: killed.append((pid, image)),
                LOCAL_PROXY_HOST,
                LOCAL_HTTP_PORT,
            )
            self.assertTrue(restored)
            self.assertIn((77, "xwarp-core.exe"), killed)
            self.assertIn((78, "sing-box.exe"), killed)
            self.assertFalse(os.path.exists(backup))

    def test_startup_leaves_a_live_session_alone(self):
        killed = []
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_process_session(backup, lock_path_for(backup), [{"pid": 9, "image": "sing-box.exe"}])
            try:
                restored = startup_housekeeping(
                    MemoryProxyStore(),
                    backup,
                    lock_path_for(backup),
                    lambda pid, image=None: killed.append(pid),
                    LOCAL_PROXY_HOST,
                    LOCAL_HTTP_PORT,
                )
                self.assertFalse(restored)
                self.assertEqual(killed, [])
                self.assertTrue(os.path.exists(backup))
            finally:
                session.close()

    def test_owner_mismatch_does_not_stop_processes(self):
        killed = []
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            session = begin_process_session(backup, lock_path_for(backup), [{"pid": 3, "image": "xwarp-core.exe"}])
            session.lock.release()
            try:
                self.assertFalse(restore_backup_if_present(
                    backup, MemoryProxyStore(), 999999, lambda pid, image=None: killed.append(pid)
                ))
                self.assertEqual(killed, [])
                self.assertTrue(os.path.exists(backup))
            finally:
                session.close()

    def test_leftover_pac_backup_is_restored_instead_of_replaced_blindly(self):
        store = MemoryProxyStore({
            "ProxyEnable": 0,
            "ProxyServer": None,
            "ProxyOverride": None,
            "AutoConfigURL": "http://127.0.0.1:10810/proxy.pac?v=abc",
        })
        with tempfile.TemporaryDirectory() as directory:
            backup = os.path.join(directory, "proxy_backup.json")
            write_json_atomic(backup, {"owner_pid": 1, "settings": _user_proxy()})
            session = begin_process_session(
                backup,
                lock_path_for(backup),
                [{"pid": 4, "image": "sing-box.exe"}],
                store=store,
            )
            try:
                self.assertEqual(store.read(), _user_proxy())
                with open(backup, encoding="utf-8") as handle:
                    saved = json.load(handle)
                self.assertNotIn("AutoConfigURL", json.dumps(saved))
            finally:
                session.close(store)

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
        self.assertIsNone(current["AutoConfigURL"])

    def test_foreign_pac_is_not_ours(self):
        self.assertTrue(is_our_pac_url("http://127.0.0.1:10810/proxy.pac?v=abc"))
        self.assertFalse(is_our_pac_url("http://proxy.example/proxy.pac"))

    def test_guard_command_has_no_key_material(self):
        command = guard_command(12, os.path.join(tempfile.gettempdir(), "proxy_backup.json"))
        self.assertIn("--release-tun-on-exit", command)
        blob = " ".join(command)
        self.assertNotIn("XWARP://", blob)
        self.assertNotIn("hy2://", blob)
        self.assertTrue(ProxySessionLock(os.path.join(tempfile.gettempdir(), "unused.lock")))


if __name__ == "__main__":
    unittest.main()
