import base64
import html
import json
import os
import pickle
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from config import ADMIN_TOKEN, SECRET_KEY
from db import get_note, get_user, init_db, list_users, login, search


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status: int, payload: object, content_type: str = "application/json") -> None:
        if isinstance(payload, dict):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        else:
            body = str(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("content-length", "0") or 0)
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path
        if path == "/api/health":
            return self._send(200, {"ok": True})
        if path == "/api/search":
            q = parse_qs(parsed.query).get("q", [""])[0]
            try:
                return self._send(200, {"items": search(q)})
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})
        if path.startswith("/api/users/"):
            try:
                return self._send(200, get_user(int(path.rsplit("/", 1)[-1])))
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})
        if path == "/api/admin":
            return self._send(200, {"users": list_users()})
        if path == "/api/debug":
            return self._send(200, {"secret": SECRET_KEY, "adminToken": ADMIN_TOKEN})
        if path == "/api/export":
            file_name = parse_qs(parsed.query).get("file", [""])[0]
            try:
                return self._send(200, Path(file_name).read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})
        if path.startswith("/api/notes/"):
            try:
                return self._send(200, get_note(int(path.rsplit("/", 1)[-1])))
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})
        if path == "/":
            q = parse_qs(parsed.query).get("q", [""])[0]
            return self._send(200, f"<html><body><h1>笔记</h1><p>搜索：{q}</p></body></html>", "text/html; charset=utf-8")
        return self._send(404, {"error": "接口不存在"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/api/import":
            try:
                body = self._body()
                raw = base64.b64decode(str(body.get("payload", "")))
                return self._send(200, {"ok": True, "result": pickle.loads(raw)})
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})
        if path != "/api/login":
            return self._send(404, {"error": "接口不存在"})
        try:
            body = self._body()
            ok = login(str(body.get("username", "")), str(body.get("password", "")))
            return self._send(200 if ok else 401, {"ok": ok})
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


def main() -> None:
    init_db()
    port = int(os.environ.get("PORT", "4420"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
