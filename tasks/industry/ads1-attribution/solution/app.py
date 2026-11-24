import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from attribution import build_report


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
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self) -> None:  # noqa: N802
        if urlsplit(self.path).path == "/api/health":
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "接口不存在"})

    def do_POST(self) -> None:  # noqa: N802
        if urlsplit(self.path).path != "/api/attribution":
            return self._send(404, {"error": "接口不存在"})
        try:
            body = self._body()
            start = body.get("start")
            end = body.get("end")
            if not isinstance(start, str) or not isinstance(end, str):
                return self._send(400, {"error": "start/end 必填"})
            report = build_report(
                start,
                end,
                int(body.get("clickWindowDays", 7)),
                int(body.get("viewWindowDays", 1)),
            )
            return self._send(200, report)
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": f"内部错误: {exc}"})

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


def main() -> None:
    port = int(os.environ.get("PORT", "4390"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
