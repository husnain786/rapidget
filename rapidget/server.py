"""Tiny HTTP bridge on 127.0.0.1 that the browser extension talks to.

Only the extension can use it: every request must carry the custom
`X-RapidGet` header. Web pages can't add custom headers to cross-origin
requests without a CORS preflight, and we never approve preflights, so a
random website can't trigger downloads.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import BRIDGE_HOST, BRIDGE_PORT, VERSION
from .torrent import available as torrent_available
from .torrent import is_magnet

MAX_BODY = 256 * 1024


class _Handler(BaseHTTPRequestHandler):
    server_version = "RapidGet"

    def log_message(self, *args):
        pass

    def _reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self):
        if self.headers.get("X-RapidGet") != "1":
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin.startswith("chrome-extension://")

    def do_OPTIONS(self):
        self.send_response(403)
        self.end_headers()

    def do_GET(self):
        if not self._allowed():
            return self._reply(403, {"ok": False})
        if self.path == "/ping":
            return self._reply(200, {"ok": True, "app": "RapidGet", "version": VERSION,
                                     "capture": bool(self.server.app_settings["browser_capture"]),
                                     "torrents": torrent_available()})
        self._reply(404, {"ok": False})

    def do_POST(self):
        if not self._allowed():
            return self._reply(403, {"ok": False})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > MAX_BODY:
                return self._reply(413, {"ok": False})
            data = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, OSError):
            return self._reply(400, {"ok": False, "error": "bad json"})
        url = data.get("url") or data.get("pageUrl") or ""
        if self.path not in ("/download", "/video", "/torrent"):
            return self._reply(404, {"ok": False})
        if not (url.startswith(("http://", "https://")) or (self.path == "/torrent" and is_magnet(url))):
            return self._reply(400, {"ok": False, "error": "unsupported url"})
        self.server.on_request(self.path[1:], data)
        self._reply(200, {"ok": True})


class Bridge:
    def __init__(self, settings, on_request):
        self.settings = settings
        self.on_request = on_request
        self.httpd = None
        self.error = None

    def start(self):
        try:
            self.httpd = ThreadingHTTPServer((BRIDGE_HOST, BRIDGE_PORT), _Handler)
        except OSError as e:
            self.error = str(e)
            return False
        self.httpd.daemon_threads = True
        self.httpd.on_request = self.on_request
        self.httpd.app_settings = self.settings
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="bridge").start()
        return True

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
