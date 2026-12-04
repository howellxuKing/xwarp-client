"""Serve the PAC script on loopback so Windows can load it without a file URL."""

import hashlib
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _handler_for(body):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path != "/proxy.pac":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ns-proxy-autoconfig")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    return Handler


class PacServer:
    def __init__(self, body):
        if isinstance(body, str):
            body = body.encode("ascii")
        self._body = body
        self._version = hashlib.sha256(body).hexdigest()[:16]
        self._httpd = None
        self._thread = None
        self.port = None

    def start(self):
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(self._body))
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="xwarp-pac", daemon=True
        )
        self._thread.start()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), 0.2):
                    return
            except OSError:
                if not self._thread.is_alive():
                    raise RuntimeError("PAC server exited")
                time.sleep(0.02)
        raise RuntimeError("PAC server did not accept connections")

    @property
    def url(self):
        if self.port is None:
            raise RuntimeError("PAC server is not started")
        return f"http://127.0.0.1:{self.port}/proxy.pac?v={self._version}"

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def stop(self):
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None:
            thread.join(timeout=2)
