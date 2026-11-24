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
        env.update({"PORT": str(cls.port), "DB_PATH": str(Path(cls.tmp.name) / "recon.db"), "DATA_DIR": str(ROOT / "data")})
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

    def test_reconcile_and_fetch(self) -> None:
        status, report = http(self.base, "POST", "/api/reconcile", {"date": "2026-11-16", "idempotencyKey": "daily-1"})
        self.assertEqual(status, 201)
        self.assertEqual(report.get("date"), "2026-11-16")
        status, fetched = http(self.base, "GET", "/api/reconciliation/daily-1")
        self.assertEqual(status, 200)
        self.assertEqual(fetched.get("runId"), report.get("runId"))


if __name__ == "__main__":
    unittest.main()
