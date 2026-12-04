import os
import tempfile
import unittest

from core_launch import kill_pid_if_core, wait_until_listening, wait_until_ready, write_pid_file, read_pid_file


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

    def test_tun_ready_requires_the_process_and_the_adapter(self):
        state = {"up": False}

        def clock_factory():
            now = {"t": 0}

            def clock():
                now["t"] += 1
                if now["t"] >= 2:
                    state["up"] = True
                return now["t"]

            return clock

        self.assertTrue(wait_until_ready(
            FakeProcess(),
            [lambda: state["up"]],
            timeout=5,
            sleep=lambda _seconds: None,
            clock=clock_factory(),
        ))
        self.assertFalse(wait_until_ready(
            FakeProcess(alive=False),
            [lambda: True],
            timeout=5,
            sleep=lambda _seconds: None,
            clock=lambda: 0,
        ))

    def test_only_the_named_image_is_killed(self):
        killed = []
        self.assertFalse(kill_pid_if_core(
            15, lambda _pid: r"C:\Windows\notepad.exe", killed.append, "xwarp-core.exe"
        ))
        self.assertEqual(killed, [])
        self.assertTrue(kill_pid_if_core(
            15, lambda _pid: r"C:\XWarp\sing-box.exe", killed.append, "sing-box.exe"
        ))
        self.assertEqual(killed, [15])
        self.assertFalse(kill_pid_if_core(
            15, lambda _pid: r"C:\XWarp\sing-box.exe", killed.append, "xwarp-core.exe"
        ))

    def test_pid_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "xwarp-core.pid")
            write_pid_file(path, 42)
            self.assertEqual(read_pid_file(path), 42)


if __name__ == "__main__":
    unittest.main()
