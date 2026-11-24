import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from db import init_db
from pipeline import backfill, ingest, migrate, report


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/api/health":
            return self._send(200, {"ok": True})
        if path == "/api/report":
            return self._send(200, report())
        return self._send(404, {"error": "接口不存在"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if path == "/api/migrate":
                return self._send(200, migrate())
            if path == "/api/ingest":
                return self._send(200, ingest())
            if path == "/api/backfill":
                return self._send(200, backfill())
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})
        return self._send(404, {"error": "接口不存在"})

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


def main() -> None:
    init_db()
    port = int(os.environ.get("PORT", "4440"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
