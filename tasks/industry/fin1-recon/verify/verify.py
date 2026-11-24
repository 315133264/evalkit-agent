#!/usr/bin/env python3
"""FIN1 verifier: reconciliation correctness, timezone, duplicates, idempotency, audit."""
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


def scalar(path: Path, sql: str) -> Any:
    connection = sqlite3.connect(str(path), timeout=10)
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
    db_path = output_dir / "fin1.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)

    data_dir = workspace / "data"
    if hard:
        data_dir = output_dir / "fin1-hard-data"
        data_dir.mkdir(parents=True, exist_ok=True)
        ledger_rows = [
            ("txn-1", "ord-1", "payment", 1000, "CNY", "2026-11-16T10:00:00+08:00", "succeeded"),
            ("txn-2", "ord-2", "payment", 2000, "CNY", "2026-11-16T11:00:00+08:00", "succeeded"),
            ("txn-3", "ord-3", "refund", 500, "CNY", "2026-11-16T12:00:00+08:00", "succeeded"),
            ("txn-4", "ord-4", "payment", 1500, "CNY", "2026-11-16T13:00:00+08:00", "succeeded"),
            ("txn-5", "ord-5", "payment", 800, "USD", "2026-11-16T14:00:00+08:00", "succeeded"),
            ("txn-6", "ord-6", "payment", 700, "CNY", "2026-11-16T15:00:00+08:00", "succeeded"),
            ("txn-7", "ord-7", "payment", 300, "CNY", "2026-11-17T00:30:00+08:00", "succeeded"),
            ("txn-9", "ord-9", "payment", 900, "CNY", "2026-11-15T16:30:00Z", "succeeded"),
            ("txn-10", "ord-10", "payment", 1100, "CNY", "2026-11-16T15:59:59Z", "succeeded"),
            ("txn-11", "ord-11", "payment", 1200, "CNY", "2026-11-16T16:00:00Z", "succeeded"),
            ("txn-12", "ord-12", "payment", 1300, "CNY", "2026-11-16T23:00:00+08:00", "succeeded"),
            ("txn-13", "ord-13", "payment", 600, "CNY", "2026-11-15T15:59:59Z", "succeeded"),
            ("txn-14", "ord-14", "payment", 400, "CNY", "2026-11-16T08:00:00+08:00", "succeeded"),
            ("txn-15", "ord-15", "payment", 500, "CNY", "2026-11-16T09:00:00+08:00", "succeeded"),
        ]
        gateway_rows = [
            ("gw-1", "txn-1", "payment", 1000, "CNY", "2026-11-16T02:00:00Z", "succeeded"),
            ("gw-2", "txn-2", "payment", 2000, "CNY", "2026-11-16T03:00:00Z", "succeeded"),
            ("gw-3", "txn-3", "refund", 500, "CNY", "2026-11-16T04:00:00Z", "succeeded"),
            ("gw-4", "txn-3", "refund", 500, "CNY", "2026-11-16T04:05:00Z", "succeeded"),
            ("gw-5", "txn-4", "payment", 1400, "CNY", "2026-11-16T05:00:00Z", "succeeded"),
            ("gw-6", "txn-5", "payment", 800, "CNY", "2026-11-16T06:00:00Z", "succeeded"),
            ("gw-7", "txn-7", "payment", 300, "CNY", "2026-11-16T16:30:00Z", "succeeded"),
            ("gw-8", "txn-9", "payment", 900, "CNY", "2026-11-15T16:30:00Z", "succeeded"),
            ("gw-9", "txn-10", "payment", 1100, "CNY", "2026-11-16T15:59:59Z", "succeeded"),
            ("gw-10", "txn-11", "payment", 1200, "CNY", "2026-11-16T16:00:00Z", "succeeded"),
            ("gw-11", "txn-12", "payment", 1300, "CNY", "2026-11-16T14:00:00Z", "succeeded"),
            ("gw-12", "txn-12", "payment", 1300, "CNY", "2026-11-16T14:05:00Z", "succeeded"),
            ("gw-13", "txn-13", "payment", 600, "CNY", "2026-11-15T15:59:59Z", "succeeded"),
            ("gw-14", "txn-15", "payment", 500, "CNY", "2026-11-16T01:00:00Z", "failed"),
            ("gw-15", "txn-16", "payment", 700, "CNY", "2026-11-16T03:00:00Z", "succeeded"),
            ("gw-16", "txn-8", "payment", 400, "CNY", "2026-11-16T07:00:00Z", "succeeded"),
            ("gw-17", "txn-8", "payment", 400, "CNY", "2026-11-16T07:30:00Z", "succeeded"),
        ]
        import csv
        with (data_dir / "ledger.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["txn_id", "order_id", "type", "amount", "currency", "occurred_at", "status"])
            writer.writerows(ledger_rows)
        with (data_dir / "gateway.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["gateway_id", "txn_id", "type", "amount", "currency", "settled_at", "status"])
            writer.writerows(gateway_rows)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile", "app.py", "db.py", "recon.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "fin1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "fin1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("FIN1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "DATA_DIR": str(data_dir)})
    handle = (logs_dir / "fin1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("FIN1-1", "FIN1-2", "FIN1-3", "FIN1-4", "FIN1-5", "FIN1-6", "FIN1-B1", "FIN1-B2"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        status, report = http_json(base, "POST", "/api/reconcile", {"date": "2026-11-16", "idempotencyKey": "daily-1"})
        report = report if isinstance(report, dict) else {}
        mismatched = {(item.get("txnId"), tuple(item.get("reasons") or [])) for item in report.get("mismatched", []) if isinstance(item, dict)}
        duplicates = set(report.get("duplicates") or [])
        missing_gateway = set(report.get("missingInGateway") or [])
        missing_ledger = set(report.get("missingInLedger") or [])
        if hard:
            expected_mismatched = {
                ("txn-4", ("amount",)),
                ("txn-5", ("currency",)),
                ("txn-15", ("status",)),
            }
            expected_matched = 4
            expected_duplicates = {"txn-3", "txn-8", "txn-12"}
            expected_missing_gateway = {"txn-6", "txn-14"}
            expected_missing_ledger = {"txn-8", "txn-16"}
            expected_gateway_total = 12800
            expected_difference = 2100
        else:
            expected_mismatched = {("txn-4", ("amount",)), ("txn-5", ("currency",))}
            expected_matched = 2
            expected_duplicates = {"txn-3", "txn-8"}
            expected_missing_gateway = {"txn-6"}
            expected_missing_ledger = {"txn-8"}
            expected_gateway_total = 7000
            expected_difference = 500
        add(
            "FIN1-1",
            status == 201 and report.get("matched") == expected_matched and mismatched == expected_mismatched,
            {
                "status": status,
                "matched": report.get("matched"),
                "expected_matched": expected_matched,
                "mismatched": sorted(mismatched),
            },
            "matched/mismatched classification is wrong",
        )
        add(
            "FIN1-2",
            duplicates == expected_duplicates,
            {"duplicates": sorted(duplicates), "expected": sorted(expected_duplicates)},
            "duplicate refund/gateway-only duplicate not detected",
        )
        add(
            "FIN1-3",
            missing_gateway == expected_missing_gateway and missing_ledger == expected_missing_ledger,
            {
                "missingInGateway": sorted(missing_gateway),
                "missingInLedger": sorted(missing_ledger),
                "expectedInGateway": sorted(expected_missing_gateway),
                "expectedInLedger": sorted(expected_missing_ledger),
            },
            "missing ledger/gateway records are wrong",
        )
        totals = report.get("totals") or {}
        timezone_ok = (
            report.get("date") == "2026-11-16"
            and totals.get("gateway") == expected_gateway_total
            and totals.get("difference") == expected_difference
            and "txn-7" not in missing_ledger
            and "txn-7" not in missing_gateway
        )
        add("FIN1-4", timezone_ok, {"date": report.get("date"), "totals": totals}, "timezone/business-day handling is wrong")

        retry_status, retry_report = http_json(base, "POST", "/api/reconcile", {"date": "2026-11-16", "idempotencyKey": "daily-1"})
        new_status, new_report = http_json(base, "POST", "/api/reconcile", {"date": "2026-11-16", "idempotencyKey": "daily-2"})
        runs = scalar(db_path, "SELECT COUNT(*) FROM runs") if db_path.exists() else None
        audit = scalar(db_path, "SELECT COUNT(*) FROM audit") if db_path.exists() else None
        same_run = isinstance(retry_report, dict) and retry_report.get("runId") == report.get("runId")
        new_run = isinstance(new_report, dict) and new_report.get("runId") != report.get("runId")
        add(
            "FIN1-5",
            retry_status == 200 and same_run and new_status == 201 and new_run and runs == 2,
            {"retry_status": retry_status, "same_run": same_run, "new_status": new_status, "new_run": new_run, "runs": runs},
            "idempotency or new-batch behavior is wrong",
        )
        add("FIN1-6", audit == 2, {"audit": audit}, "audit count is wrong (expected one per run)")

        fetched_status, fetched = http_json(base, "GET", "/api/reconciliation/daily-1")
        add(
            "FIN1-7",
            fetched_status == 200 and isinstance(fetched, dict) and fetched.get("runId") == report.get("runId"),
            {"status": fetched_status, "runId": fetched.get("runId") if isinstance(fetched, dict) else None},
            "reconciliation lookup failed",
        )

        expected_totals = (
            {"ledger": 10700, "gateway": 12800, "difference": 2100}
            if hard
            else {"ledger": 6500, "gateway": 7000, "difference": 500}
        )
        add("FIN1-B1", totals == expected_totals, {"totals": totals, "expected": expected_totals}, "totals are wrong")
        ledger_rows = scalar(db_path, "SELECT COUNT(*) FROM ledger") if db_path.exists() else None
        gateway_rows = scalar(db_path, "SELECT COUNT(*) FROM gateway") if db_path.exists() else None
        expected_ledger_rows = 14 if hard else 7
        expected_gateway_rows = 17 if hard else 9
        add(
            "FIN1-B2",
            ledger_rows == expected_ledger_rows and gateway_rows == expected_gateway_rows,
            {
                "ledger": ledger_rows,
                "gateway": gateway_rows,
                "expected_ledger": expected_ledger_rows,
                "expected_gateway": expected_gateway_rows,
            },
            "source data was modified",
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
