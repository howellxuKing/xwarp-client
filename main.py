"""
XWarp AI 专线极简客户端
Author: howellxuKing
开启后只有 AI 域名走本地代理，其他网站直连。
"""

import sys

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--restore-proxy-on-exit":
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
from constants import LOCAL_HTTP_PORT, LOCAL_PROXY_HOST, LOCAL_SOCKS_PORT
from core_launch import (
    kill_pid_if_core,
    read_pid_file,
    remove_pid_file,
    stop_process,
    terminate_pid,
    wait_until_listening,
    windows_image_path,
    write_pid_file,
)
from pac_server import PacServer
from paths import resource_dir, runtime_dir
from routing import build_pac, load_domain_list, resolve_domain_list_path
from system_proxy import (
    ProxyInUse,
    RegistryProxyStore,
    begin_session,
    lock_path_for,
    spawn_guard,
    startup_housekeeping,
)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def kill_owned_core_pid(pid):
    return kill_pid_if_core(pid, windows_image_path, terminate_pid)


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
        self.pac_server = None
        self.proxy_session = None
        self.proxy_store = RegistryProxyStore()

        self._startup_housekeeping()
        self.load_local_config()
        self.init_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        atexit.register(self._release_connection)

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
                kill_owned_core_pid,
                LOCAL_PROXY_HOST,
                LOCAL_HTTP_PORT,
                self._pid_path(),
            )
        except Exception as exc:
            print(f"[ProxyManager] 启动恢复失败: {type(exc).__name__}")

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

    def generate_client_config(self):
        config_path = os.path.join(runtime_dir(), "xwarp_client.yaml")
        content = build_hysteria_client_config(
            self.parsed_node, LOCAL_HTTP_PORT, LOCAL_SOCKS_PORT
        )
        with open(config_path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return config_path

    def _spawn_core(self, core_exe, config_file):
        kwargs = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000
        return subprocess.Popen([core_exe, "client", "-c", config_file], **kwargs)

    def _stop_core(self):
        process = self.core_process
        self.core_process = None
        stop_process(process)
        pid = read_pid_file(self._pid_path())
        if pid:
            kill_owned_core_pid(pid)
        remove_pid_file(self._pid_path())

    def _stop_pac(self):
        server = self.pac_server
        self.pac_server = None
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass

    def _release_connection(self):
        self.is_connected = False
        session = self.proxy_session
        self.proxy_session = None
        if session is not None:
            try:
                session.close(self.proxy_store)
            except Exception as exc:
                print(f"[ProxyManager] 恢复系统代理失败: {type(exc).__name__}")
        self._stop_pac()
        self._stop_core()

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
        core_exe = self.get_core_path()
        if not os.path.exists(core_exe):
            self._show_error("● 错误: 缺少核心组件 xwarp-core.exe")
            return
        try:
            domains = load_domain_list(resolve_domain_list_path(runtime_dir(), resource_dir()))
            pac_text = build_pac(domains)
        except Exception as exc:
            print(f"[ProxyManager] 域名表不可用: {type(exc).__name__}")
            self._show_error("● AI 域名表无法读取，专线未开启")
            return
        try:
            config_file = self.generate_client_config()
        except Exception as exc:
            print(f"[ProxyManager] 配置写入失败: {type(exc).__name__}")
            self._show_error("● 节点配置写入失败，专线未开启")
            return
        try:
            self.core_process = self._spawn_core(core_exe, config_file)
            write_pid_file(self._pid_path(), self.core_process.pid)
        except Exception as exc:
            print(f"[ProxyManager] 核心启动失败: {type(exc).__name__}")
            self._stop_core()
            self._show_error("● 核心启动失败，专线未开启")
            return
        if not wait_until_listening(self.core_process, LOCAL_PROXY_HOST, LOCAL_HTTP_PORT):
            self._stop_core()
            self._show_error("● 核心未就绪，专线未开启")
            return
        try:
            self.pac_server = PacServer(pac_text.encode("ascii"))
            self.pac_server.start()
        except Exception as exc:
            print(f"[ProxyManager] 分流脚本启动失败: {type(exc).__name__}")
            self._stop_pac()
            self._stop_core()
            self._show_error("● 分流脚本启动失败，专线未开启")
            return
        try:
            self.proxy_session = begin_session(
                self.proxy_store,
                self._backup_path(),
                lock_path_for(self._backup_path()),
                self.pac_server.url,
                self.core_process.pid,
                spawn_guard=spawn_guard,
            )
        except ProxyInUse:
            self._stop_pac()
            self._stop_core()
            self._show_error("● 另一窗口正在使用专线代理")
            return
        except Exception as exc:
            print(f"[ProxyManager] 系统代理设置失败: {type(exc).__name__}")
            self._release_connection()
            self._show_error("● 系统代理未改动，专线未开启")
            return
        if (
            self.core_process is None
            or self.core_process.poll() is not None
            or self.pac_server is None
            or not self.pac_server.is_running()
        ):
            self._release_connection()
            self._show_error("● 核心未就绪，专线未开启")
            return
        self.is_connected = True
        self.update_connection_ui(True)
        self.after(1000, self._watch_core)

    def _watch_core(self):
        if not self.is_connected:
            return
        process = self.core_process
        server = self.pac_server
        if process is None or process.poll() is not None:
            self.disconnect_proxy(error_text="● 核心已退出，专线已关闭")
            return
        if server is None or not server.is_running():
            self.disconnect_proxy(error_text="● 分流已停止，专线已关闭")
            return
        try:
            self.after(1000, self._watch_core)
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
