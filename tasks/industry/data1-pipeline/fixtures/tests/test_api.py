import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(base: str, method: str, path: str):
    request = urllib.request.Request(base + path, method=method, headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = __import__("tempfile").TemporaryDirectory()
        cls.port = free_port()
        cls.process = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py")], cwd=str(ROOT),
            env={**os.environ, "PORT": str(cls.port), "DB_PATH": str(Path(cls.tmp.name) / "p.db"), "DATA_DIR": str(ROOT / "data")},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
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
        cls.process.wait(timeout=5)
        cls.tmp.cleanup()

    def test_health_and_report(self) -> None:
        status, body = http(self.base, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(body.get("ok"))
        status, report = http(self.base, "GET", "/api/report")
        self.assertEqual(status, 200)
        self.assertIn("events", report)


if __name__ == "__main__":
    unittest.main()
