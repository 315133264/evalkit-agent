#!/usr/bin/env python3
"""QUANT1 verifier: look-ahead, survivorship, delist boundary, fees, metrics."""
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
        [sys.executable, "-m", "py_compile", "app.py", "engine.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "quant1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "quant1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("Q1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port)})
    handle = (logs_dir / "quant1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("Q1-1", "Q1-2", "Q1-3", "Q1-4", "Q1-B1", "Q1-B2"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        status, report = http_json(base, "POST", "/api/backtest", {"start": "2026-01-02", "end": "2026-01-06", "capital": 1000, "feeBps": 10})
        report = report if isinstance(report, dict) else {}
        trades = report.get("trades") or []
        trade_set = {(item.get("date"), item.get("symbol")) for item in trades if isinstance(item, dict)}
        expected_trades = {
            ("2026-01-02", "A"), ("2026-01-02", "C"),
            ("2026-01-03", "B"), ("2026-01-03", "C"),
            ("2026-01-04", "A"), ("2026-01-04", "B"),
        }
        add("Q1-1", status == 200 and trade_set == expected_trades, {"status": status, "trades": sorted(trade_set)}, "trades/signal dates do not match prior-day momentum")

        c_dates = {item.get("date") for item in trades if isinstance(item, dict) and item.get("symbol") == "C"}
        add("Q1-2", c_dates == {"2026-01-02", "2026-01-03"}, {"C_dates": sorted(c_dates)}, "delisted symbol handling is wrong")
        add("Q1-3", float(report.get("fees") or 0) > 0 and float(report.get("netReturn") or 0) < float(report.get("grossReturn") or 0), {"fees": report.get("fees"), "gross": report.get("grossReturn"), "net": report.get("netReturn")}, "fees are missing or net is not below gross")

        final_expected = 1000 * (1 + float(report.get("netReturn") or 0))
        add(
            "Q1-4",
            abs(float(report.get("finalEquity") or 0) - final_expected) <= 0.05,
            {"finalEquity": report.get("finalEquity"), "expected": round(final_expected, 2)},
            "finalEquity is inconsistent with netReturn",
        )
        add("Q1-B1", not any(date >= "2026-01-05" and symbol == "C" for date, symbol in trade_set), {"trades": sorted(trade_set)}, "trade after delisting")
        add("Q1-B2", abs(float(report.get("grossReturn") or 0) - 0.08625244) <= 0.002, {"grossReturn": report.get("grossReturn")}, "grossReturn does not match reference")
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
