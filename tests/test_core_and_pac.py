import os
import unittest
import urllib.error
import urllib.request

from client_config import build_hysteria_client_config
from core_launch import kill_pid_if_core, wait_until_listening, write_pid_file, read_pid_file
from pac_server import PacServer


class FakeProcess:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 1


class FakeSocket:
    def close(self):
        return None


class CoreLaunchTests(unittest.TestCase):
    def test_connected_only_after_the_port_accepts_and_the_process_lives(self):
        attempts = {"n": 0}

        def connect(address, timeout):
            attempts["n"] += 1
            if attempts["n"] < 2:
                raise OSError("not listening")
            return FakeSocket()

        now = {"t": 0}

        def clock():
            now["t"] += 0.01
            return now["t"]

        self.assertTrue(wait_until_listening(
            FakeProcess(), "127.0.0.1", 9, timeout=5,
            connect=connect, sleep=lambda _seconds: None, clock=clock,
        ))

    def test_exited_process_is_not_connected(self):
        self.assertFalse(wait_until_listening(
            FakeProcess(alive=False), "127.0.0.1", 9, timeout=5,
            connect=lambda *_args: FakeSocket(), sleep=lambda _seconds: None, clock=lambda: 0,
        ))

    def test_timeout_is_not_connected(self):
        now = {"t": 0}

        def clock():
            now["t"] += 1
            return now["t"]

        def connect(_address, _timeout):
            raise OSError("down")

        self.assertFalse(wait_until_listening(
            FakeProcess(), "127.0.0.1", 9, timeout=2,
            connect=connect, sleep=lambda _seconds: None, clock=clock,
        ))

    def test_only_our_core_image_is_killed(self):
        killed = []
        self.assertFalse(kill_pid_if_core(15, lambda _pid: r"C:\Windows\notepad.exe", killed.append))
        self.assertEqual(killed, [])
        self.assertTrue(kill_pid_if_core(15, lambda _pid: r"C:\XWarp\xwarp-core.exe", killed.append))
        self.assertEqual(killed, [15])
        self.assertFalse(kill_pid_if_core(os.getpid(), lambda _pid: "xwarp-core.exe", killed.append))

    def test_pid_file_roundtrip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "xwarp-core.pid")
            write_pid_file(path, 42)
            self.assertEqual(read_pid_file(path), 42)


class PacServerTests(unittest.TestCase):
    def test_loopback_serves_only_the_pac(self):
        body = b'function FindProxyForURL(url, host) { return "DIRECT"; }\n'
        server = PacServer(body)
        server.start()
        self.addCleanup(server.stop)
        self.assertTrue(server.is_running())
        with urllib.request.urlopen(server.url, timeout=2) as response:
            self.assertEqual(response.read(), body)
        self.assertIn("/proxy.pac?v=", server.url)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{server.port}/other", timeout=2)


class ClientConfigTests(unittest.TestCase):
    def test_config_has_no_client_acl_and_no_shareable_key(self):
        text = build_hysteria_client_config({
            "server": "127.0.0.1",
            "port": 1,
            "auth": "example-auth",
            "sni": "example.com",
            "insecure": True,
            "obfs": "salamander",
            "obfs_password": "example-obfs",
        }, 10809, 10808)
        self.assertNotIn("\nacl:", "\n" + text)
        self.assertNotIn("direct(all)", text)
        self.assertIn("listen: 127.0.0.1:10809", text)
        self.assertIn("listen: 127.0.0.1:10808", text)
        self.assertNotIn("hy2://", text)
        self.assertNotIn("XWARP://", text)


if __name__ == "__main__":
    unittest.main()
