"""API locale : GET http://127.0.0.1:8000/stores"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STORES = Path("data/source/stores.json")


class StoresHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/stores" or not STORES.exists():
            self.send_error(404)
            return
        body = STORES.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print("API sur http://127.0.0.1:8000/stores (Ctrl+C pour arrêter)")
    ThreadingHTTPServer(("127.0.0.1", 8000), StoresHandler).serve_forever()
