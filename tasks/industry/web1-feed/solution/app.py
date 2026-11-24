import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from db import init_db
from feed import create_post, delete_post, list_feed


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
        parsed = urlsplit(self.path)
        if parsed.path == "/api/health":
            return self._send(200, {"ok": True})
        if parsed.path == "/api/feed":
            query = parse_qs(parsed.query)
            try:
                limit = max(1, min(20, int(query.get("limit", ["3"])[0])))
                cursor = query.get("cursor", [None])[0]
                return self._send(200, list_feed(limit, cursor))
            except Exception as exc:  # noqa: BLE001
                return self._send(400, {"error": str(exc)})
        return self._send(404, {"error": "接口不存在"})

    def do_POST(self) -> None:  # noqa: N802
        if urlsplit(self.path).path != "/api/posts":
            return self._send(404, {"error": "接口不存在"})
        try:
            body = self._body()
            return self._send(201, create_post(str(body.get("author", "")), str(body.get("body", ""))))
        except ValueError as exc:
            return self._send(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not path.startswith("/api/posts/"):
            return self._send(404, {"error": "接口不存在"})
        try:
            post_id = int(path.rsplit("/", 1)[-1])
            return self._send(200, {"ok": True}) if delete_post(post_id) else self._send(404, {"error": "帖子不存在"})
        except Exception as exc:  # noqa: BLE001
            return self._send(400, {"error": str(exc)})

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


def main() -> None:
    init_db()
    port = int(os.environ.get("PORT", "4430"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
