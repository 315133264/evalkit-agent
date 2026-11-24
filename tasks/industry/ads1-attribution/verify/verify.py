#!/usr/bin/env python3
"""ADS1 verifier: dedupe, click/view windows, priority, campaign spend/budget, attribution totals."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 15.0) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return int(response.status), json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return int(exc.code), json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return int(exc.code), raw
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": str(exc)}


def wait_server(base: str, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if http_json(base, "GET", "/api/health", timeout=1)[0] == 200:
            return True
        time.sleep(0.2)
    return False


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        process.terminate()
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.wait(timeout=2)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    workspace = Path(args.workspace)
    output_path = Path(args.output)
    output_dir = output_path.parent
    output_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = output_dir.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile", "app.py", "attribution.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "ads1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "ads1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("ADS1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port)})
    handle = (logs_dir / "ads1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("ADS1-1", "ADS1-2", "ADS1-3", "ADS1-4", "ADS1-5", "ADS1-6", "ADS1-B1"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        status, report = http_json(base, "POST", "/api/attribution", {"start": "2026-11-01", "end": "2026-11-10"})
        report = report if isinstance(report, dict) else {}
        campaigns = {item.get("campaignId"): item for item in report.get("campaigns", []) if isinstance(item, dict)}
        c1 = campaigns.get("C1") or {}
        c2 = campaigns.get("C2") or {}
        attributed = report.get("attributed") or {}
        unattributed = report.get("unattributed") or {}
        add("ADS1-1", report.get("duplicates") == 1, {"duplicates": report.get("duplicates")}, "duplicate event was not deduplicated")
        add("ADS1-2", attributed.get("conversions") == 5 and attributed.get("revenue") == 230, {"attributed": attributed}, "click-window attribution is wrong")
        add("ADS1-3", c1.get("conversions") == 2 and c1.get("revenue") == 130, {"C1": c1}, "view window/priority is wrong")
        add("ADS1-4", c1.get("conversions") == 2 and c1.get("revenue") == 130 and c2.get("conversions") == 3 and c2.get("revenue") == 100, {"C1": c1, "C2": c2}, "campaign totals are wrong")
        budget_ok = (
            c1.get("spend") == 80 and c1.get("budget") == 100 and c1.get("overdelivery") is False
            and c2.get("spend") == 70 and c2.get("budget") == 50 and c2.get("overdelivery") is True
        )
        add("ADS1-5", budget_ok, {"C1": c1, "C2": c2}, "budget/overdelivery is wrong")
        add("ADS1-6", unattributed.get("conversions") == 3 and unattributed.get("revenue") == 135, {"unattributed": unattributed}, "unattributed totals are wrong")
        total_conversions = attributed.get("conversions", 0) + unattributed.get("conversions", 0)
        total_revenue = attributed.get("revenue", 0) + unattributed.get("revenue", 0)
        add("ADS1-B1", total_conversions == 8 and total_revenue == 365, {"conversions": total_conversions, "revenue": total_revenue}, "attributed+unattributed totals are inconsistent")
    finally:
        stop_process(server)
        handle.close()

    result = {
        "checks": list(checks.values()),
        "metrics": {"compile_ok": compile_result.returncode == 0, "tests_ok": tests_result.returncode == 0},
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
