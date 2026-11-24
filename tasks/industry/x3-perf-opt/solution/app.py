import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from cancel import cancel_order
from db import incr, init_db, metrics, seed_large, today
from orders import create_order, get_order, list_orders
from patch import patch_order
from report import daily_report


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

    def _error(self, status: int, message: str) -> None:
        self._send(status, {"error": message})

    def do_GET(self) -> None:  # noqa: N802
        incr("requests")
        parsed = urlsplit(self.path)
        path = parsed.path
        if path == "/api/health":
            return self._send(200, {"ok": True})
        if path == "/api/metrics":
            return self._send(200, metrics())
        if path == "/api/orders":
            return self._send(200, {"items": list_orders()})
        if path.startswith("/api/orders/"):
            order_id = path[len("/api/orders/"):]
            order = get_order(order_id)
            return self._send(200, order) if order else self._error(404, "订单不存在")
        if path == "/api/reports/daily":
            day = parse_qs(parsed.query).get("date", [None])[0] or today()
            return self._send(200, daily_report(day))
        return self._error(404, "接口不存在")

    def do_POST(self) -> None:  # noqa: N802
        incr("requests")
        path = urlsplit(self.path).path
        try:
            body = self._body()
            if path == "/api/orders":
                key = self.headers.get("Idempotency-Key")
                order, created = create_order(body, key)
                return self._send(201 if created else 200, order)
            if path.startswith("/api/orders/") and path.endswith("/cancel"):
                order_id = path[len("/api/orders/"): -len("/cancel")]
                order = cancel_order(order_id)
                return self._send(200, order) if order else self._error(404, "订单不存在")
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(500, f"内部错误: {exc}")
        return self._error(404, "接口不存在")

    def do_PATCH(self) -> None:  # noqa: N802
        incr("requests")
        path = urlsplit(self.path).path
        try:
            if path.startswith("/api/orders/"):
                order_id = path[len("/api/orders/"):]
                order = patch_order(order_id, self._body())
                return self._send(200, order) if order else self._error(404, "订单不存在")
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._error(500, f"内部错误: {exc}")
        return self._error(404, "接口不存在")

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


def main() -> None:
    init_db()
    seed_large()
    port = int(os.environ.get("PORT", "4370"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"orders service listening on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
