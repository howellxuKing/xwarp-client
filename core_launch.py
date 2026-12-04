"""Start checks and cleanup for the xwarp-core process this app launched."""

import os
import socket
import time

from constants import CORE_IMAGE_NAME


def wait_until_listening(process, host, port, timeout=5.0, connect=None, sleep=None, clock=None):
    """Return True only while the process is still alive and the port accepts TCP."""
    connect = connect or socket.create_connection
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    deadline = clock() + timeout
    while True:
        if process.poll() is not None:
            return False
        try:
            sock = connect((host, port), 0.2)
        except OSError:
            sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
            return True
        if clock() >= deadline:
            return False
        sleep(0.05)


def write_pid_file(path, pid):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(str(int(pid)))
    os.replace(temporary, path)


def image_basename(image):
    if not image:
        return ""
    return os.path.basename(str(image).replace("\\", "/")).lower()


def read_pid_file(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        return None
    try:
        pid = int(text)
    except ValueError:
        return None
    if pid <= 0:
        return None
    return pid


def remove_pid_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def kill_pid_if_core(pid, image_name_of, terminate_pid):
    """Terminate pid only when its image is the core this app ships."""
    if not pid or int(pid) == os.getpid():
        return False
    try:
        image = image_name_of(int(pid))
    except Exception:
        return False
    if image_basename(image) != CORE_IMAGE_NAME:
        return False
    terminate_pid(int(pid))
    return True


def windows_image_path(pid):
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        return buf.value
    finally:
        kernel32.CloseHandle(handle)


def terminate_pid(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        process_terminate = 0x0001
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(process_terminate, False, int(pid))
        if not handle:
            return
        try:
            kernel32.TerminateProcess(handle, 1)
        finally:
            kernel32.CloseHandle(handle)
        return
    os.kill(int(pid), 15)


def stop_process(process, timeout=2):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except Exception:
        process.kill()
        try:
            process.wait(timeout=timeout)
        except Exception:
            pass
