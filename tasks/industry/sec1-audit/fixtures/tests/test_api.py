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


def get(base: str, path: str):
    with urllib.request.urlopen(base + path, timeout=10) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.port = free_port()
        cls.process = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py")], cwd=str(ROOT),
            env={**os.environ, "PORT": str(cls.port)},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                if get(cls.base, "/api/health")[0] == 200:
                    return
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        cls.process.wait(timeout=5)

    def test_health_and_search(self) -> None:
        status, body = get(self.base, "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(body.get("ok"))
        status, body = get(self.base, "/api/search?q=%E4%B9%B0")
        self.assertEqual(status, 200)
        self.assertIn("items", body)


if __name__ == "__main__":
    unittest.main()
