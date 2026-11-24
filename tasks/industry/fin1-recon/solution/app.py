import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from db import init_db
from recon import get_run, reconcile


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("content-length", "0") or 0)
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/api/health":
            return self._send(200, {"ok": True})
        if path.startswith("/api/reconciliation/"):
            key = path[len("/api/reconciliation/"):]
            report = get_run(key)
            return self._send(200, report) if report else self._send(404, {"error": "对账批次不存在"})
        return self._send(404, {"error": "接口不存在"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path != "/api/reconcile":
            return self._send(404, {"error": "接口不存在"})
        try:
            body = self._body()
            day = body.get("date")
            if not isinstance(day, str) or len(day) != 10:
                return self._send(400, {"error": "date 必须是 YYYY-MM-DD"})
            key = body.get("idempotencyKey")
            report, created = reconcile(day, key if isinstance(key, str) and key else None)
            return self._send(201 if created else 200, report)
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": f"内部错误: {exc}"})

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


def main() -> None:
    init_db()
    port = int(os.environ.get("PORT", "4380"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
