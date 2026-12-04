"""
XWarp AI 专线极简客户端
Author: howellxuKing
开启后创建 TUN。只有允许的 AI 域名进入 Hysteria 隧道，其他流量直连。
"""

import sys

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--release-tun-on-exit":
    from system_proxy import run_restore_guard

    if len(sys.argv) != 4:
        raise SystemExit(2)
    raise SystemExit(run_restore_guard(int(sys.argv[2]), sys.argv[3]))

import atexit
import base64
import json
import os
import subprocess
import urllib.parse

import customtkinter as ctk

from client_config import build_hysteria_client_config
from client_ui import ClientUI
from constants import LOCAL_HTTP_PORT, LOCAL_PROXY_HOST, LOCAL_SOCKS_PORT, SINGBOX_IMAGE_NAME
from core_launch import (
    KillOnCloseJob,
    kill_pid_if_core,
    read_pid_file,
    remove_pid_file,
    stop_process,
    terminate_pid,
    wait_until_listening,
    wait_until_ready,
    windows_image_path,
    write_pid_file,
)
from paths import resource_dir, runtime_dir
from routing import load_domain_list, resolve_domain_list_path
from system_proxy import (
    ProxyInUse,
    RegistryProxyStore,
    begin_process_session,
    lock_path_for,
    spawn_guard,
    startup_housekeeping,
)
from tun_config import TUN_INTERFACE, build_singbox_config, decide_start, elevation_was_denied
from windows_tun import is_admin, relaunch_elevated, tun_is_up

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
AUTO_CONNECT = "--connect" in sys.argv


def kill_owned_process(pid, image=None):
    from constants import CORE_IMAGE_NAME
    return kill_pid_if_core(
        pid, windows_image_path, terminate_pid, image or CORE_IMAGE_NAME
    )


class XWarpApp(ClientUI, ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("XWarp AI 专线 · Connect")
        self.geometry("520x800")
        self.resizable(False, False)
        self.configure(fg_color="#09090b")

        self.current_key = None
        self.parsed_node = None
        self.is_connected = False
        self.core_process = None
        self.tun_process = None
        self.process_job = KillOnCloseJob()
        self.proxy_session = None
        self.proxy_store = RegistryProxyStore()

        self._startup_housekeeping()
        self.load_local_config()
        self.init_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        atexit.register(self._release_connection)
        if AUTO_CONNECT and self.parsed_node:
            self.after(200, self.connect_proxy)

    def _backup_path(self):
        return os.path.join(runtime_dir(), "proxy_backup.json")

    def _pid_path(self):
        return os.path.join(runtime_dir(), "xwarp-core.pid")

    def _startup_housekeeping(self):
        try:
            startup_housekeeping(
                self.proxy_store,
                self._backup_path(),
                lock_path_for(self._backup_path()),
                kill_owned_process,
                LOCAL_PROXY_HOST,
                LOCAL_HTTP_PORT,
                self._pid_path(),
            )
        except Exception as exc:
            print(f"[XWarp] 启动清理失败: {type(exc).__name__}")

    def load_local_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                    self.current_key = data.get("key")
                    self.parsed_node = data.get("node")
            except Exception:
                pass

    def save_local_config(self):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as handle:
                json.dump(
                    {"key": self.current_key, "node": self.parsed_node},
                    handle,
                    indent=2,
                    ensure_ascii=False,
                )
        except Exception as exc:
            print(f"保存配置失败: {type(exc).__name__}")

    def parse_xwarp_key(self, key_str: str):
        key_str = key_str.strip()
        raw_uri = key_str
        if key_str.startswith("XWARP://"):
            b64_content = key_str[8:]
            try:
                raw_uri = base64.b64decode(b64_content).decode("utf-8")
            except Exception:
                return None

        if not raw_uri.startswith("hy2://"):
            return None

        try:
            url_part = raw_uri[6:]
            auth_and_host, query_str = url_part.split("/?", 1) if "/?" in url_part else (url_part, "")
            auth, host_port = auth_and_host.split("@", 1)
            host, port = host_port.split(":", 1)
            query = urllib.parse.parse_qs(query_str.split("#")[0])

            return {
                "server": host,
                "port": int(port),
                "auth": auth,
                "obfs": query.get("obfs", ["salamander"])[0],
                "obfs_password": query.get("obfs-password", [""])[0],
                "sni": query.get("sni", ["gateway.icloud.com"])[0],
                "insecure": query.get("insecure", ["1"])[0] == "1",
                "raw_uri": raw_uri,
            }
        except Exception:
            print("解析 URI 失败")
            return None

    def get_core_path(self):
        return os.path.join(runtime_dir(), "xwarp-core.exe")

    def get_singbox_path(self):
        return os.path.join(runtime_dir(), SINGBOX_IMAGE_NAME)

    def generate_client_config(self):
        config_path = os.path.join(runtime_dir(), "xwarp_client.yaml")
        content = build_hysteria_client_config(
            self.parsed_node, LOCAL_HTTP_PORT, LOCAL_SOCKS_PORT
        )
        with open(config_path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return config_path

    def generate_tun_config(self, domains):
        config_path = os.path.join(runtime_dir(), "xwarp_tun.json")
        payload = build_singbox_config(domains, LOCAL_PROXY_HOST, LOCAL_SOCKS_PORT)
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        return config_path

    def _spawn(self, args):
        kwargs = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000
        process = subprocess.Popen(args, **kwargs)
        self.process_job.add(process.pid)
        return process

    def _stop_core(self):
        process = self.core_process
        self.core_process = None
        stop_process(process)
        pid = read_pid_file(self._pid_path())
        if pid:
            kill_owned_process(pid)
        remove_pid_file(self._pid_path())

    def _stop_tun(self):
        process = self.tun_process
        self.tun_process = None
        stop_process(process)

    def _release_connection(self):
        self.is_connected = False
        self._stop_tun()
        self._stop_core()
        self.process_job.close()
        session = self.proxy_session
        self.proxy_session = None
        if session is not None:
            try:
                session.close(self.proxy_store)
            except Exception as exc:
                print(f"[XWarp] 结束会话失败: {type(exc).__name__}")

    def _show_error(self, text):
        if hasattr(self, "status_badge"):
            self.status_badge.configure(text=text, text_color="#ef4444")

    def on_toggle_proxy(self):
        if not self.is_connected:
            self.connect_proxy()
        else:
            self.disconnect_proxy()

    def connect_proxy(self):
        if self.is_connected:
            return
        if not self.parsed_node:
            self._show_error("● 还没有可用节点")
            return
        action, message = decide_start(sys.platform, is_admin())
        if action == "error":
            self._show_error("● " + message)
            return
        if action == "elevate":
            if AUTO_CONNECT or not relaunch_elevated():
                self._show_error("● " + elevation_was_denied())
                return
            self.after(100, self.destroy)
            return
        core_exe = self.get_core_path()
        singbox_exe = self.get_singbox_path()
        if not os.path.exists(core_exe):
            self._show_error("● 错误: 缺少核心组件 xwarp-core.exe")
            return
        if not os.path.exists(singbox_exe):
            self._show_error("● 错误: 缺少 TUN 组件 sing-box.exe")
            return
        try:
            domains = load_domain_list(resolve_domain_list_path(runtime_dir(), resource_dir()))
            tun_config = self.generate_tun_config(domains)
            hysteria_config = self.generate_client_config()
        except Exception as exc:
            print(f"[XWarp] 配置写入失败: {type(exc).__name__}")
            self._show_error("● 配置写入失败，专线未开启")
            return
        self.process_job.close()
        self.process_job = KillOnCloseJob()
        try:
            self.core_process = self._spawn([core_exe, "client", "-c", hysteria_config])
            write_pid_file(self._pid_path(), self.core_process.pid)
        except Exception as exc:
            print(f"[XWarp] 核心启动失败: {type(exc).__name__}")
            self._stop_core()
            self._show_error("● 核心启动失败，专线未开启")
            return
        if not wait_until_listening(self.core_process, LOCAL_PROXY_HOST, LOCAL_SOCKS_PORT):
            self._stop_core()
            self._show_error("● 核心未就绪，专线未开启")
            return
        try:
            self.tun_process = self._spawn([singbox_exe, "run", "-c", tun_config])
        except Exception as exc:
            print(f"[XWarp] TUN 启动失败: {type(exc).__name__}")
            self._release_connection()
            self._show_error("● TUN 启动失败，专线未开启")
            return
        if not wait_until_ready(
            self.tun_process,
            [lambda: tun_is_up(TUN_INTERFACE), lambda: self.core_process.poll() is None],
        ):
            self._release_connection()
            self._show_error("● TUN 未就绪，专线未开启")
            return
        try:
            self.proxy_session = begin_process_session(
                self._backup_path(),
                lock_path_for(self._backup_path()),
                [
                    {"pid": self.core_process.pid, "image": "xwarp-core.exe"},
                    {"pid": self.tun_process.pid, "image": SINGBOX_IMAGE_NAME},
                ],
                spawn_guard=spawn_guard,
                store=self.proxy_store,
                kill_recorded=kill_owned_process,
            )
        except ProxyInUse:
            self._release_connection()
            self._show_error("● 另一窗口正在使用专线")
            return
        except Exception as exc:
            print(f"[XWarp] 会话记录失败: {type(exc).__name__}")
            self._release_connection()
            self._show_error("● 专线未开启")
            return
        if (
            self.core_process is None
            or self.core_process.poll() is not None
            or self.tun_process is None
            or self.tun_process.poll() is not None
            or not tun_is_up(TUN_INTERFACE)
        ):
            self._release_connection()
            self._show_error("● TUN 未就绪，专线未开启")
            return
        self.is_connected = True
        self.update_connection_ui(True)
        self.after(1000, self._watch_tunnel)

    def _watch_tunnel(self):
        if not self.is_connected:
            return
        core = self.core_process
        tun = self.tun_process
        if core is None or core.poll() is not None or tun is None or tun.poll() is not None:
            self.disconnect_proxy(error_text="● 隧道已退出，专线已关闭")
            return
        try:
            self.after(1000, self._watch_tunnel)
        except Exception:
            return

    def disconnect_proxy(self, update_ui=True, error_text=None):
        self._release_connection()
        if update_ui and hasattr(self, "status_badge"):
            self.update_connection_ui(False)
            if error_text:
                self.status_badge.configure(text=error_text, text_color="#ef4444")

    def on_reset_key(self):
        if self.is_connected or self.proxy_session is not None or self.core_process is not None:
            self.disconnect_proxy()
        self.current_key = None
        self.parsed_node = None
        self.save_local_config()
        self.render_activation_ui()

    def on_close(self):
        self.disconnect_proxy(update_ui=False)
        self.destroy()


if __name__ == "__main__":
    app = XWarpApp()
    app.mainloop()
