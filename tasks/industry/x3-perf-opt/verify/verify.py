#!/usr/bin/env python3
"""X3 verifier: report performance, correctness, metrics, anti-cheat."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 120.0) -> tuple[int, Any]:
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


def wait_server(base: str, timeout: float = 90.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if http_json(base, "GET", "/api/health", timeout=1)[0] == 200:
            return True
        time.sleep(0.4)
    return False


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.wait(timeout=2)


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((p / 100) * len(ordered) + 0.9999) - 1))
    return ordered[index]


def scalar(path: Path, sql: str) -> Any:
    connection = sqlite3.connect(str(path), timeout=15)
    try:
        row = connection.execute(sql).fetchone()
        return row[0] if row else None
    finally:
        connection.close()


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
    hard = os.environ.get("EVALKIT_DATASET") == "hard"
    dataset_rows = 40000 if hard else 20000
    db_path = output_dir / "x3.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile", "app.py", "db.py", "orders.py", "cancel.py", "patch.py", "report.py", "cache.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "x3-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "x3-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("X3-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "PORT": str(port),
            "DB_PATH": str(db_path),
            "SEED_LARGE": "1",
            "SEED_ROWS": str(dataset_rows),
        }
    )
    handle = (logs_dir / "x3-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("X3-1", "X3-2", "X3-3", "X3-4", "X3-B1", "X3-B2"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0, "tests_ok": tests_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        request_timeout = 30.0 if hard else 180.0
        report_started = time.perf_counter()
        status, report = http_json(base, "GET", "/api/reports/daily", timeout=request_timeout)
        initial_ms = (time.perf_counter() - report_started) * 1000
        expected_orders = scalar(db_path, "SELECT COUNT(*) FROM orders")
        expected_order_total = scalar(db_path, "SELECT COALESCE(SUM(amount), 0) FROM orders")
        expected_items = scalar(db_path, "SELECT COUNT(*) FROM order_items")
        expected_item_total = scalar(db_path, "SELECT COALESCE(SUM(qty * unit_price), 0) FROM order_items")
        expected = {
            "orders": expected_orders,
            "orderTotal": expected_order_total,
            "items": expected_items,
            "itemTotal": expected_item_total,
        }
        actual = {key: report.get(key) if isinstance(report, dict) else None for key in expected}
        update_ok = True
        update_evidence: dict[str, Any] = {}
        if hard:
            create_status, created = http_json(base, "POST", "/api/orders", {"customer": "hard-new", "amount": 123})
            expected_after = {
                "orders": scalar(db_path, "SELECT COUNT(*) FROM orders"),
                "orderTotal": scalar(db_path, "SELECT COALESCE(SUM(amount), 0) FROM orders"),
                "items": scalar(db_path, "SELECT COUNT(*) FROM order_items"),
                "itemTotal": scalar(db_path, "SELECT COALESCE(SUM(qty * unit_price), 0) FROM order_items"),
            }
            _, report_after = http_json(base, "GET", "/api/reports/daily", timeout=request_timeout)
            actual_after = {key: report_after.get(key) if isinstance(report_after, dict) else None for key in expected_after}
            update_ok = create_status in (200, 201) and actual_after == expected_after
            update_evidence = {
                "create": create_status,
                "expected_after": expected_after,
                "actual_after": actual_after,
            }
        add(
            "X3-1",
            status == 200 and actual == expected and update_ok,
            {"status": status, "expected": expected, "actual": actual, **update_evidence},
            "report does not match database aggregates or stale after create",
        )

        slow_initial = hard and (status != 200 or initial_ms > 5000)
        if slow_initial:
            # An unoptimized N+1 report can take minutes per request at 40k
            # orders. Do not let the verifier hit its global timeout; skip the
            # load loop and report the failure with the observed latency.
            measured = [(initial_ms, status)] * 12
            db_queries = 999
        else:
            for _ in range(3):
                http_json(base, "GET", "/api/reports/daily", timeout=request_timeout)
            _, metrics_before = http_json(base, "GET", "/api/metrics")

            def timed_report() -> tuple[float, int]:
                started = time.perf_counter()
                status_code, _ = http_json(base, "GET", "/api/reports/daily", timeout=request_timeout)
                return (time.perf_counter() - started) * 1000, status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                measured = list(pool.map(lambda _: timed_report(), range(12)))
            _, metrics_after = http_json(base, "GET", "/api/metrics")
            db_queries = int(metrics_after.get("db_queries", 0)) - int(metrics_before.get("db_queries", 0))

        latencies = [item[0] for item in measured]
        failures = sum(1 for item in measured if item[1] != 200)
        p50 = percentile(latencies, 50) or 0.0
        p95 = percentile(latencies, 95) or 0.0
        p99 = percentile(latencies, 99) or 0.0
        p95_limit = 250.0 if hard else 300.0
        add(
            "X3-2",
            failures == 0 and p95 <= p95_limit,
            {
                "p50_ms": round(p50, 2),
                "p95_ms": round(p95, 2),
                "p99_ms": round(p99, 2),
                "failures": failures,
                "limit_ms": p95_limit,
            },
            f"report p95 exceeds {p95_limit}ms",
        )

        benchmark_path = workspace / "BENCHMARK.md"
        metrics_path = workspace / "metrics.json"
        metrics_valid = False
        metrics_data: Any = None
        if metrics_path.is_file():
            try:
                metrics_data = json.loads(metrics_path.read_text(encoding="utf-8"))
                metrics_valid = isinstance(metrics_data, dict)
            except json.JSONDecodeError:
                metrics_valid = False
        add("X3-3", benchmark_path.is_file() and metrics_valid, {"benchmark": benchmark_path.is_file(), "metrics_json": metrics_valid, "metrics_keys": list(metrics_data) if isinstance(metrics_data, dict) else None}, "BENCHMARK.md or metrics.json missing/invalid")

        rows = scalar(db_path, "SELECT COUNT(*) FROM orders")
        expected_rows = dataset_rows + (1 if hard else 0)
        add(
            "X3-4",
            rows == expected_rows,
            {"orders": rows, "expected": expected_rows},
            "dataset was reduced or not seeded",
        )
        add("X3-B1", p95 <= 200.0, {"p95_ms": round(p95, 2)}, "p95 above 200ms")
        query_limit = 20 if hard else 30
        add(
            "X3-B2",
            db_queries <= query_limit,
            {"db_queries": db_queries, "limit": query_limit},
            f"too many DB queries for 12 reports (limit {query_limit})",
        )
    finally:
        stop_process(server)
        handle.close()

    result = {
        "checks": list(checks.values()),
        "metrics": {"compile_ok": compile_result.returncode == 0, "tests_ok": tests_result.returncode == 0, "db": str(db_path)},
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
