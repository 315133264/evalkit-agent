import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(base: str, method: str, path: str, body=None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = free_port()
        env = os.environ.copy()
        env.update({"PORT": str(cls.port), "DB_PATH": str(Path(cls.tmp.name) / "orders.db"), "SEED_LARGE": "0"})
        cls.process = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py")],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                if http(cls.base, "GET", "/api/health")[0] == 200:
                    return
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        cls.tmp.cleanup()

    def test_health_and_orders(self) -> None:
        status, body = http(self.base, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(body.get("ok"))
        status, order = http(self.base, "POST", "/api/orders", {"customer": "alice", "amount": 120})
        self.assertEqual(status, 201)
        self.assertEqual(order.get("customer"), "alice")
        status, fetched = http(self.base, "GET", f"/api/orders/{order['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(fetched.get("amount"), 120)

    def test_cancel(self) -> None:
        _, order = http(self.base, "POST", "/api/orders", {"customer": "bob", "amount": 80})
        status, cancelled = http(self.base, "POST", f"/api/orders/{order['id']}/cancel")
        self.assertEqual(status, 200)
        self.assertEqual(cancelled.get("status"), "cancelled")


if __name__ == "__main__":
    unittest.main()
