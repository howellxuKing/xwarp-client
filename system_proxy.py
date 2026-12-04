"""Clean up an old system-proxy leak and track the TUN processes we started.

Connect does not enable a PAC or a manual proxy. If an older build left
127.0.0.1:10809 or this app's PAC URL behind, startup turns that off. A guard
waits on the session lock and, if the window is killed, stops only the
xwarp-core and sing-box processes recorded for that session.
"""

import json
import os
import subprocess
import sys
import tempfile

SETTING_NAMES = ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL")

# Written by the previous client as a manual bypass list. It is not a user
# preference when it is paired with this app's own proxy server.
OLD_CLIENT_OVERRIDE = (
    "<local>;*.cn;*.baidu.com;*.qq.com;*.bilibili.com;*.taobao.com;*.jd.com"
)


class ProxyInUse(Exception):
    pass


def proxy_enabled(value):
    try:
        return int(value) == 1
    except (TypeError, ValueError):
        return False


def is_local_proxy_server(value, host, port):
    if not isinstance(value, str):
        return False
    return value.strip() == f"{host}:{port}"


def is_our_pac_url(url):
    if not isinstance(url, str) or not url:
        return False
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        return False
    return parsed.path == "/proxy.pac"


def lock_path_for(backup_path):
    root, _ext = os.path.splitext(backup_path)
    return root + ".lock"


def write_json_atomic(path, payload):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".proxy-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def read_backup(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    settings = data.get("settings")
    processes = data.get("processes")
    if settings is not None and not isinstance(settings, dict):
        return None
    if processes is not None and not isinstance(processes, list):
        return None
    if not isinstance(settings, dict) and not processes and not data.get("core_pid"):
        return None
    return data


def restore_settings(store, snapshot):
    store.apply({name: snapshot.get(name) for name in SETTING_NAMES})
    store.notify()


def clear_leaked_local_proxy(store, host, port):
    """Turn off a manual proxy left behind by the previous client build."""
    values = store.read()
    changes = {}
    if is_local_proxy_server(values.get("ProxyServer"), host, port):
        changes["ProxyServer"] = None
        if proxy_enabled(values.get("ProxyEnable")):
            changes["ProxyEnable"] = 0
        if values.get("ProxyOverride") == OLD_CLIENT_OVERRIDE:
            changes["ProxyOverride"] = None
    if is_our_pac_url(values.get("AutoConfigURL")):
        changes["AutoConfigURL"] = None
        server = values.get("ProxyServer")
        manual_is_ours = server is None or is_local_proxy_server(server, host, port)
        if proxy_enabled(values.get("ProxyEnable")) and manual_is_ours:
            changes["ProxyEnable"] = 0
    if not changes:
        return False
    store.apply(changes)
    store.notify()
    return True


def _stop_recorded(data, kill_core):
    if kill_core is None:
        return
    targets = []
    if data.get("core_pid"):
        targets.append((data.get("core_pid"), "xwarp-core.exe"))
    for item in data.get("processes") or []:
        if isinstance(item, dict) and item.get("pid"):
            targets.append((item.get("pid"), item.get("image") or "xwarp-core.exe"))
    for pid, image in targets:
        try:
            kill_core(pid, image)
        except TypeError:
            try:
                kill_core(pid)
            except Exception:
                pass
        except Exception:
            pass


def restore_backup_if_present(backup_path, store, owner_pid, kill_core):
    data = read_backup(backup_path)
    if data is None or not os.path.exists(backup_path):
        return False
    if owner_pid is not None and data.get("owner_pid") != owner_pid:
        return False
    _stop_recorded(data, kill_core)
    if isinstance(data.get("settings"), dict) and store is not None:
        restore_settings(store, data["settings"])
    try:
        os.remove(backup_path)
    except FileNotFoundError:
        pass
    return True


class MemoryProxyStore:
    def __init__(self, values=None):
        self.values = {}
        if values:
            self.values.update(values)
        self.notifications = 0

    def read(self):
        return {name: self.values.get(name) for name in SETTING_NAMES}

    def apply(self, changes):
        for name, value in changes.items():
            if name not in SETTING_NAMES:
                raise ValueError(name)
            if value is None:
                self.values.pop(name, None)
            else:
                self.values[name] = value

    def notify(self):
        self.notifications += 1


class RegistryProxyStore:
    KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"

    def read(self):
        import winreg

        result = {name: None for name in SETTING_NAMES}
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY_PATH, 0, winreg.KEY_READ)
        except OSError:
            return result
        with key:
            for name in SETTING_NAMES:
                try:
                    value, _typ = winreg.QueryValueEx(key, name)
                except FileNotFoundError:
                    continue
                result[name] = value
        return result

    def apply(self, changes):
        import winreg

        access = winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY_PATH, 0, access)
        with key:
            for name, value in changes.items():
                if name not in SETTING_NAMES:
                    raise ValueError(name)
                if value is None:
                    try:
                        winreg.DeleteValue(key, name)
                    except FileNotFoundError:
                        pass
                    continue
                if name == "ProxyEnable":
                    winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(value))
                else:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))

    def notify(self):
        try:
            import ctypes

            internet_set_option = ctypes.windll.Wininet.InternetSetOptionW
            for option in (39, 37, 95):
                internet_set_option(0, option, 0, 0)
        except Exception:
            return


class ProxySessionLock:
    """Exclusive session lock released by the OS if the holding process dies."""

    MUTEX_NAME = "Local\\XWarpAiProxy"

    def __init__(self, path):
        self.path = path
        self._fh = None
        self._mutex = None

    def acquire(self, blocking):
        if sys.platform == "win32":
            return self._acquire_windows(blocking)
        return self._acquire_posix(blocking)

    def release(self):
        if sys.platform == "win32":
            self._release_windows()
            return
        self._release_posix()

    def _acquire_posix(self, blocking):
        import fcntl

        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        handle = open(self.path, "a+")
        flags = fcntl.LOCK_EX
        if not blocking:
            flags |= fcntl.LOCK_NB
        try:
            fcntl.flock(handle.fileno(), flags)
        except BlockingIOError:
            handle.close()
            return False
        self._fh = handle
        return True

    def _release_posix(self):
        if self._fh is None:
            return
        import fcntl

        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None

    def _acquire_windows(self, blocking):
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.CreateMutexW(None, False, self.MUTEX_NAME)
        if not handle:
            raise OSError("CreateMutexW failed")
        timeout = 0xFFFFFFFF if blocking else 0
        result = kernel32.WaitForSingleObject(handle, timeout)
        if result in (0, 0x80):
            self._mutex = handle
            return True
        kernel32.CloseHandle(handle)
        if result == 0x102:
            return False
        raise OSError("WaitForSingleObject failed")

    def _release_windows(self):
        if not self._mutex:
            return
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel32.ReleaseMutex.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.ReleaseMutex(self._mutex)
        kernel32.CloseHandle(self._mutex)
        self._mutex = None


class ProxySession:
    def __init__(self, snapshot, backup_path, lock, guard):
        self.snapshot = snapshot
        self.backup_path = backup_path
        self.lock = lock
        self.guard = guard
        self._closed = False

    def close(self, store=None):
        if self._closed:
            return
        self._closed = True
        restored = self.snapshot is None
        try:
            if self.snapshot is not None and store is not None:
                restore_settings(store, self.snapshot)
                restored = True
        finally:
            if restored:
                try:
                    os.remove(self.backup_path)
                except FileNotFoundError:
                    pass
            self.lock.release()
            if self.guard is not None and self.guard.poll() is None:
                try:
                    self.guard.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.guard.kill()


def begin_process_session(backup_path, lock_path, processes, spawn_guard=None, store=None, kill_recorded=None):
    """Record the TUN processes this app started. Does not enable a system proxy."""
    lock = ProxySessionLock(lock_path)
    if not lock.acquire(blocking=False):
        raise ProxyInUse()
    try:
        if os.path.exists(backup_path):
            restore_backup_if_present(backup_path, store, None, kill_recorded)
        write_json_atomic(backup_path, {
            "owner_pid": os.getpid(),
            "processes": list(processes),
        })
    except Exception:
        lock.release()
        raise
    guard = None
    if spawn_guard is not None:
        try:
            guard = spawn_guard(os.getpid(), os.path.abspath(backup_path))
        except OSError:
            guard = None
    return ProxySession(None, backup_path, lock, guard)


def _kill_recorded_pid(pid_path, kill_core):
    if not pid_path or kill_core is None:
        return
    from core_launch import read_pid_file, remove_pid_file

    pid = read_pid_file(pid_path)
    if pid:
        try:
            kill_core(pid)
        except Exception:
            pass
    remove_pid_file(pid_path)


def startup_housekeeping(store, backup_path, lock_path, kill_core, host, port, pid_path=None):
    """Restore a dead session. Leave the proxy alone when another live session holds the lock."""
    if os.path.exists(backup_path):
        lock = ProxySessionLock(lock_path)
        if not lock.acquire(blocking=False):
            return False
        try:
            if read_backup(backup_path) is None:
                try:
                    os.remove(backup_path)
                except FileNotFoundError:
                    pass
                restored = clear_leaked_local_proxy(store, host, port)
            else:
                restored = restore_backup_if_present(backup_path, store, None, kill_core)
            _kill_recorded_pid(pid_path, kill_core)
        finally:
            lock.release()
        return restored
    restored = clear_leaked_local_proxy(store, host, port)
    _kill_recorded_pid(pid_path, kill_core)
    return restored


def guard_command(owner_pid, backup_path):
    args = ["--release-tun-on-exit", str(int(owner_pid)), os.path.abspath(backup_path)]
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    main_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    return [sys.executable, main_py, *args]


def spawn_guard(owner_pid, backup_path):
    command = guard_command(owner_pid, backup_path)
    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        # Detach so ending the UI process does not also end the restore guard.
        kwargs["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000
    return subprocess.Popen(command, **kwargs)


def run_restore_guard(owner_pid, backup_path):
    backup_path = os.path.abspath(backup_path)
    lock = ProxySessionLock(lock_path_for(backup_path))
    if not lock.acquire(blocking=True):
        return 1
    try:
        from core_launch import kill_pid_if_core, terminate_pid, windows_image_path

        def kill_core(pid, image=None):
            from constants import CORE_IMAGE_NAME
            kill_pid_if_core(
                pid, windows_image_path, terminate_pid, image or CORE_IMAGE_NAME
            )

        restore_backup_if_present(backup_path, RegistryProxyStore(), int(owner_pid), kill_core)
    finally:
        lock.release()
    return 0
