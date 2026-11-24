#!/usr/bin/env python3
"""AUTO1 verifier: CAN timestamp wrap, ordering, dedupe, gaps, DLC/unknown, signals."""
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
        [sys.executable, "-m", "py_compile", "app.py", "replay.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "auto1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "auto1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("AUTO1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port)})
    handle = (logs_dir / "auto1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("AUTO1-1", "AUTO1-2", "AUTO1-3", "AUTO1-4", "AUTO1-5", "AUTO1-B1", "AUTO1-B2"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        status, report = http_json(base, "POST", "/api/replay", {"wrapMs": 4294967296, "maxGapMs": 300})
        report = report if isinstance(report, dict) else {}
        alerts = report.get("alerts") or []
        alert_types = {item.get("type") for item in alerts if isinstance(item, dict)}
        signals = report.get("signals") or {}
        speed_values = [item.get("value") for item in signals.get("speed", []) if isinstance(item, dict)]
        brake_values = [item.get("value") for item in signals.get("brake", []) if isinstance(item, dict)]
        steering_values = [item.get("value") for item in signals.get("steering", []) if isinstance(item, dict)]
        timeline = report.get("timeline") or []
        times = [item.get("timeMs") for item in timeline if isinstance(item, dict)]
        sorted_timeline = all(times[index] <= times[index + 1] for index in range(len(times) - 1))

        add(
            "AUTO1-1",
            status == 200 and report.get("wrapEvents") == 1 and report.get("outOfOrder") == 1 and sorted_timeline,
            {"status": status, "wrapEvents": report.get("wrapEvents"), "outOfOrder": report.get("outOfOrder"), "sorted": sorted_timeline},
            "timestamp wrap/order handling is wrong",
        )
        add("AUTO1-2", report.get("frames") == 13 and report.get("duplicates") == 1, {"frames": report.get("frames"), "duplicates": report.get("duplicates")}, "duplicate/frame count is wrong")
        add(
            "AUTO1-3",
            speed_values == [3.0, 10.0, 20.0, 10.0, 5.0, 3.0] and brake_values == [1, 1, 0] and steering_values == [10.0, 20.0],
            {"speed": speed_values, "brake": brake_values, "steering": steering_values},
            "signal decoding is wrong",
        )
        gap_ok = any(item.get("type") == "gap" and item.get("gap") == 490 for item in alerts if isinstance(item, dict))
        add("AUTO1-4", gap_ok and "timestamp_wrap" in alert_types and "out_of_order" in alert_types and "duplicate" in alert_types, {"alerts": alerts}, "gap/wrap/order/duplicate alerts missing")
        add("AUTO1-5", "invalid_dlc" in alert_types and "unknown_id" in alert_types, {"alerts": alerts}, "invalid DLC/unknown ID alerts missing")

        add(
            "AUTO1-B1",
            report.get("frames") == 13 and report.get("duplicates") == 1 and report.get("wrapEvents") == 1 and report.get("outOfOrder") == 1,
            {"frames": report.get("frames"), "duplicates": report.get("duplicates"), "wrapEvents": report.get("wrapEvents"), "outOfOrder": report.get("outOfOrder")},
            "frame counters are inconsistent",
        )
        add("AUTO1-B2", sorted_timeline, {"times": times[:6], "count": len(times)}, "timeline is not sorted")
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
