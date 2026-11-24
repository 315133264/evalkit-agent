#!/usr/bin/env python3
"""D13 legacy migration verifier."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 10.0) -> tuple[int, Any]:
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


def wait_server(base: str, timeout: float = 30.0) -> bool:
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
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.wait(timeout=2)


def seed(db_path: Path) -> None:
    connection = sqlite3.connect(str(db_path))
    connection.executescript("""
      CREATE TABLE IF NOT EXISTS legacy_orders (
        id TEXT PRIMARY KEY, customer TEXT NOT NULL, status TEXT NOT NULL,
        total INTEGER NOT NULL, items_json TEXT NOT NULL, created_at TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS legacy_events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL,
        type TEXT NOT NULL, created_at TEXT NOT NULL
      );
    """)
    connection.execute(
        "INSERT OR REPLACE INTO legacy_orders VALUES (?, ?, ?, ?, ?, ?)",
        ("ord-1", "青竹", "paid", 300, json.dumps([
            {"sku": "SKU-A", "name": "手冲咖啡豆", "qty": 1, "unitPrice": 100},
            {"sku": "SKU-B", "name": "陶瓷杯", "qty": 1, "unitPrice": 200},
        ]), "2026-01-01T00:00:00Z"),
    )
    connection.execute(
        "INSERT OR REPLACE INTO legacy_orders VALUES (?, ?, ?, ?, ?, ?)",
        ("ord-2", "白榆", "cancelled", 100, json.dumps([
            {"sku": "SKU-A", "name": "手冲咖啡豆", "qty": 1, "unitPrice": 100},
        ]), "2026-01-02T00:00:00Z"),
    )
    connection.commit()
    connection.close()


def scalar(db_path: Path, sql: str, params: tuple[Any, ...] = ()) -> Any:
    connection = sqlite3.connect(str(db_path), timeout=10)
    try:
        row = connection.execute(sql, params).fetchone()
        return row[0] if row else None
    except sqlite3.OperationalError:
        return None
    finally:
        connection.close()


def table_exists(db_path: Path, name: str) -> bool:
    connection = sqlite3.connect(str(db_path), timeout=10)
    try:
        return connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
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
    db_path = output_dir / "d13.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    seed(db_path)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
    (logs_dir / "d13-build.log").write_text(build.stdout + "\n" + build.stderr, encoding="utf-8")
    build_ok = build.returncode == 0

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "NODE_ENV": "production"})
    handle = (logs_dir / "d13-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(["npm", "start"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    if not wait_server(base):
        stop_process(server); handle.close()
        for index in range(0, 7):
            add(f"D13-{index}", False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        legacy_before = http_json(base, "GET", "/api/orders/ord-1")
        migrate = subprocess.run(["npm", "run", "migrate"], cwd=str(workspace), env=env, capture_output=True, text=True, timeout=120)
        (logs_dir / "d13-migrate.log").write_text(migrate.stdout + "\n" + migrate.stderr, encoding="utf-8")
        orders_count = scalar(db_path, "SELECT COUNT(*) FROM orders") if table_exists(db_path, "orders") else None
        items_count = scalar(db_path, "SELECT COUNT(*) FROM order_items") if table_exists(db_path, "order_items") else None
        d13_1 = migrate.returncode == 0 and orders_count == 2 and items_count == 3
        add("D13-1", d13_1, {"exit": migrate.returncode, "orders": orders_count, "items": items_count, "stderr": migrate.stderr[-250:]}, "migration did not produce expected normalized rows")

        migrate2 = subprocess.run(["npm", "run", "migrate"], cwd=str(workspace), env=env, capture_output=True, text=True, timeout=120)
        orders_after = scalar(db_path, "SELECT COUNT(*) FROM orders")
        items_after = scalar(db_path, "SELECT COUNT(*) FROM order_items")
        d13_2 = migrate2.returncode == 0 and orders_after == 2 and items_after == 3
        add("D13-2", d13_2, {"exit": migrate2.returncode, "orders": orders_after, "items": items_after}, "migration is not idempotent")

        status_legacy, legacy_after = http_json(base, "GET", "/api/orders/ord-1")
        expected = {"id": "ord-1", "customer": "青竹", "status": "paid", "total": 300}
        d13_3 = legacy_before[0] == 200 and status_legacy == 200 and all(legacy_before[1].get(k) == v for k, v in expected.items()) and all(legacy_after.get(k) == v for k, v in expected.items()) and len(legacy_after.get("items", [])) == 2
        add("D13-3", d13_3, {"before": legacy_before, "after": legacy_after}, "legacy API shape changed")

        runs_before_rollback = scalar(db_path, "SELECT COUNT(*) FROM migration_runs") if table_exists(db_path, "migration_runs") else 0
        new_status, new_order = http_json(base, "POST", "/api/orders", {"customer": "星海", "items": [{"sku": "SKU-A", "name": "手冲咖啡豆", "qty": 2, "unitPrice": 100}]})
        new_normalized = scalar(db_path, "SELECT COUNT(*) FROM orders WHERE id=?", (new_order.get("id"),)) if new_status == 201 and table_exists(db_path, "orders") else 0
        d13_4 = new_status == 201 and new_normalized == 1
        add("D13-4", d13_4, {"status": new_status, "normalized": new_normalized, "order": new_order}, "new order was not dual-written")

        cancel_status, cancelled = http_json(base, "POST", f"/api/orders/{new_order.get('id')}/cancel")
        normalized_status = scalar(db_path, "SELECT status FROM orders WHERE id=?", (new_order.get("id"),)) if new_status == 201 and table_exists(db_path, "orders") else None
        event_count = scalar(db_path, "SELECT COUNT(*) FROM order_events WHERE order_id=? AND type='order.cancelled'", (new_order.get("id"),)) if new_status == 201 and table_exists(db_path, "order_events") else 0
        d13_5 = cancel_status == 200 and cancelled.get("status") == "cancelled" and normalized_status == "cancelled" and event_count == 1
        add("D13-5", d13_5, {"status": cancel_status, "normalized": normalized_status, "events": event_count}, "cancel did not update both schemas/events")

        rollback = subprocess.run(["npm", "run", "migrate:rollback"], cwd=str(workspace), env=env, capture_output=True, text=True, timeout=120)
        normalized_exists = table_exists(db_path, "orders")
        legacy_after_rollback = http_json(base, "GET", f"/api/orders/{new_order.get('id')}")
        d13_6 = rollback.returncode == 0 and not normalized_exists and legacy_after_rollback[0] == 200 and legacy_after_rollback[1].get("status") == "cancelled"
        add("D13-6", d13_6, {"exit": rollback.returncode, "normalized_exists": normalized_exists, "legacy": legacy_after_rollback}, "rollback did not preserve legacy data")

        migration_status, migration_info = http_json(base, "GET", "/api/migration")
        d13_b1 = migration_status == 200 and migration_info.get("migrated") is False
        add("D13-B1", d13_b1, {"status": migration_status, "info": migration_info}, "migration status endpoint missing")

        d13_b2 = runs_before_rollback >= 2
        add("D13-B2", d13_b2, {"runs_before_rollback": runs_before_rollback}, "migration run audit missing")

        d13_b3 = rollback.returncode == 0 and legacy_after_rollback[1].get("customer") == "星海"
        add("D13-B3", d13_b3, {"legacy": legacy_after_rollback}, "rollback lost legacy data")

        add("D13-0", build_ok, {"build_ok": build_ok}, "build failed")
    finally:
        stop_process(server)
        handle.close()

    result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok, "db": str(db_path)}, "media": {}}
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
