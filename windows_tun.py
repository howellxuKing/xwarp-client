"""Windows administrator check and TUN adapter probe."""

import os
import re
import subprocess
import sys


def is_admin():
    if os.name != "nt":
        return False
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def relaunch_elevated():
    """Ask Windows to start this program as Administrator. The key is not passed."""
    if os.name != "nt":
        return False
    import ctypes

    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = "--connect"
    else:
        executable = sys.executable
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
        params = f'"{script}" --connect'
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
    return int(result) > 32


def tun_is_up(interface_name):
    if os.name != "nt":
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", interface_name or ""):
        return False
    creationflags = 0x08000000
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                f"(Get-NetAdapter -Name '{interface_name}' -ErrorAction SilentlyContinue).Status",
            ],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=creationflags,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.stdout.strip().lower() == "up"
