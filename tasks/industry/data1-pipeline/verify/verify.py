#!/usr/bin/env python3
"""DATA1 verifier: schema migration, dedupe, backfill, ingest/backfill idempotency, report."""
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


def db_info(path: Path) -> dict[str, Any]:
    connection = sqlite3.connect(str(path), timeout=10)
    try:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(events)").fetchall()}
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(events)").fetchall()}
        count = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        unique_events = connection.execute("SELECT COUNT(DISTINCT event_id) FROM events").fetchone()[0]
        e3 = connection.execute("SELECT COUNT(*) FROM events WHERE event_id = 'e3'").fetchone()[0]
        try:
            amount_cents = connection.execute("SELECT amount_cents FROM events WHERE event_id = 'e1'").fetchone()
        except sqlite3.OperationalError:
            amount_cents = None
        return {
            "columns": sorted(columns),
            "indexes": sorted(indexes),
            "count": count,
            "unique_events": unique_events,
            "e3": e3,
            "e1_amount_cents": amount_cents[0] if amount_cents else None,
        }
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
    db_path = output_dir / "data1.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile", "app.py", "db.py", "pipeline.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "data1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "data1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("DATA1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "DATA_DIR": str(workspace / "data")})
    handle = (logs_dir / "data1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("DATA1-1", "DATA1-2", "DATA1-3", "DATA1-4", "DATA1-5", "DATA1-B1", "DATA1-B2"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        migrate_status, migration = http_json(base, "POST", "/api/migrate")
        info = db_info(db_path) if db_path.exists() else {}
        add(
            "DATA1-1",
            migrate_status == 200
            and migration.get("schemaVersion") == 2
            and {"status", "amount_cents", "processed_at"} <= set(info.get("columns", []))
            and any("event_id" in index for index in info.get("indexes", [])),
            {"status": migrate_status, "migration": migration, "columns": sorted(info.get("columns", []))},
            "migration/schema/unique index is wrong",
        )
        add(
            "DATA1-2",
            migration.get("events") == 6 and migration.get("duplicatesRemoved") == 1 and info.get("e3") == 1 and info.get("unique_events") == 6,
            {"migration": migration, "db": info},
            "duplicate event_id was not removed",
        )
        add(
            "DATA1-3",
            migration.get("backfilled") == 6 and info.get("e1_amount_cents") == 10000,
            {"migration": migration, "e1_amount_cents": info.get("e1_amount_cents")},
            "backfill fields are wrong",
        )

        _, migrate_again = http_json(base, "POST", "/api/migrate")
        _, ingest1 = http_json(base, "POST", "/api/ingest")
        _, ingest2 = http_json(base, "POST", "/api/ingest")
        _, backfill1 = http_json(base, "POST", "/api/backfill")
        _, backfill2 = http_json(base, "POST", "/api/backfill")
        add(
            "DATA1-4",
            ingest1.get("imported") == 0 and ingest1.get("skipped") == 7 and ingest2.get("imported") == 0 and ingest2.get("skipped") == 7,
            {"ingest1": ingest1, "ingest2": ingest2},
            "ingest is not idempotent",
        )
        add(
            "DATA1-B1",
            migrate_again.get("migrated") is False and migrate_again.get("events") == 6 and backfill1.get("updated") == 0 and backfill2.get("updated") == 0,
            {"migrate_again": migrate_again, "backfill1": backfill1, "backfill2": backfill2},
            "repeated migrate/backfill changed data",
        )
        status, report = http_json(base, "GET", "/api/report")
        expected_status = {"normal": 4, "zero": 1, "high": 1}
        add(
            "DATA1-5",
            status == 200 and report.get("schemaVersion") == 2 and report.get("events") == 6 and report.get("totalAmount") == 1300 and report.get("status") == expected_status and report.get("duplicates") == 0,
            {"status": status, "report": report},
            "report is inconsistent",
        )
        add("DATA1-B2", info.get("unique_events") == 6 and info.get("e3") == 1, {"db": info}, "event_id is not unique")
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
