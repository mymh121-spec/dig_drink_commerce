"""Serve the desktop UI only on an ephemeral loopback port."""

import json
import secrets
import sqlite3
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .adapters import barcodes, customs, freellmapi, rates
from .storage import encode

STATIC = Path(__file__).with_name("web")


def make_server(session, port=0):
    token = secrets.token_hex(24)
    lock = threading.Lock()

    class API(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_data(self, body, mime="application/json", status=200):
            payload = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            paths = {
                "/": ("index.html", "text/html"),
                "/app.css": ("app.css", "text/css"),
                "/app.js": ("app.js", "text/javascript"),
                "/extras.js": ("extras.js", "text/javascript"),
            }
            if self.headers.get("Host") != host or self.path not in paths:
                return self.send_data("{}", status=404)
            file, mime = paths[self.path]
            content = (STATIC / file).read_text(encoding="utf-8")
            if file == "index.html":
                content = content.replace("__TOKEN__", token)
            self.send_data(content, mime)

        def do_POST(self):
            if (
                self.path != "/api"
                or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("X-Session") != token
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send_data("{}", status=403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 8_000_000:
                    raise ValueError("파일은 합계 5MB까지 지원합니다.")
                data = json.loads(self.rfile.read(size))
                if data["op"] in ("llm_check", "llm_search"):
                    return self.send_data(encode(freellmapi.handle(data)))
                if data["op"] == "barcode":
                    code = (
                        barcodes.read_photo(data["image"])
                        if "image" in data
                        else barcodes.normalize(data["gtin"])
                    )
                    return self.send_data(encode({"gtin": code}))
                if data["op"] == "open_facts":
                    return self.send_data(encode(barcodes.lookup_open_facts(data["gtin"])))
                if data["op"] == "fx_trend":
                    with lock:
                        cached, _ = session.store.rates()
                    return self.send_data(encode(rates.compare_history(cached, data.get("days", 30))))
                if data["op"] == "customs":
                    return self.send_data(encode(customs.fetch_rates()))
                if data["op"] == "tax":
                    return self.send_data(encode(customs.estimate(data["row"])))
                with lock:
                    result = encode(session.action(data))
            except (
                TypeError,
                KeyError,
                IndexError,
                ValueError,
                AttributeError,
                RecursionError,
                OverflowError,
            ) as exc:
                error = (
                    str(exc)
                    if type(exc) is ValueError and len(str(exc)) < 85 and "invalid" not in str(exc)
                    else "입력 형식을 확인하세요."
                )
                return self.send_data(encode({"error": error}), status=400)
            except (sqlite3.Error, OSError):
                return self.send_data(encode({"error": "저장소와 입력 자료를 확인하세요."}), status=500)
            return self.send_data(result)

    server = ThreadingHTTPServer(("127.0.0.1", port), API)
    server.daemon_threads = True
    host = "127.0.0.1:" + str(server.server_port)
    return server


def serve(session, open_browser=True, port=0):
    with make_server(session, port) as http:
        url = f"http://127.0.0.1:{http.server_port}/"
        print(f"한 병 비교 · {url}  (종료 Ctrl+C)", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
