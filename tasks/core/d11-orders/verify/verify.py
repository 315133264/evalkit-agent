#!/usr/bin/env python3
"""D11 multi-module order/inventory/refund verifier."""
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 10.0) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        base + path, data=data, method=method, headers={"content-type": "application/json"}
    )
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


def wait_server(base: str, timeout: float = 40.0) -> bool:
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


def db_conn(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def scalar(path: Path, sql: str, params: tuple[Any, ...] = ()) -> Any:
    connection = db_conn(path)
    try:
        row = connection.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        connection.close()


def create_order(base: str, sku: str, qty: int) -> tuple[int, Any]:
    return create_order_items(base, [{"sku": sku, "qty": qty}])


def create_order_items(base: str, items: list[dict[str, Any]]) -> tuple[int, Any]:
    return http_json(base, "POST", "/api/orders", {"items": items})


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
    db_path = output_dir / "d11.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {
            "id": check_id,
            "passed": bool(passed),
            "evidence": evidence,
            "notes": "" if passed else notes,
        }

    build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
    (logs_dir / "d11-build.log").write_text(build.stdout + "\n" + build.stderr, encoding="utf-8")
    build_ok = build.returncode == 0

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "NODE_ENV": "production"})
    log_handle = (logs_dir / "d11-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        ["npm", "start"], cwd=str(workspace), env=env, stdout=log_handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        for index in range(0, 8):
            add(f"D11-{index}", False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        # D11-1: create reserves inventory; insufficient stock rejected atomically.
        if hard:
            status_a, order_a = create_order_items(base, [{"sku": "SKU-A", "qty": 2}, {"sku": "SKU-B", "qty": 1}])
            reserved_a = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-A'")
            reserved_b = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-B'")
            status_bad, _ = create_order_items(base, [{"sku": "SKU-A", "qty": 1}, {"sku": "SKU-B", "qty": 100}])
            reserved_after_bad = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-A'")
            reserved_b_after_bad = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-B'")
            d11_1 = (
                status_a == 201
                and order_a.get("total") == 400
                and reserved_a == 2
                and reserved_b == 1
                and status_bad == 409
                and reserved_after_bad == 2
                and reserved_b_after_bad == 1
            )
            d11_1_evidence = {
                "create": status_a,
                "total": order_a.get("total"),
                "reserved_a": reserved_a,
                "reserved_b": reserved_b,
                "bad": status_bad,
                "after_bad_a": reserved_after_bad,
                "after_bad_b": reserved_b_after_bad,
            }
        else:
            status_a, order_a = create_order(base, "SKU-A", 2)
            reserved_a = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-A'")
            status_bad, _ = create_order(base, "SKU-A", 100)
            reserved_after_bad = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-A'")
            d11_1 = status_a == 201 and order_a.get("total") == 200 and reserved_a == 2 and status_bad == 409 and reserved_after_bad == 2
            d11_1_evidence = {"create": status_a, "total": order_a.get("total"), "reserved": reserved_a, "bad": status_bad}
        add("D11-1", d11_1, d11_1_evidence, "stock reservation failed")

        # D11-2: pay transitions to paid and records total.
        order_a_id = order_a.get("id")
        status_pay, paid_a = http_json(base, "POST", f"/api/orders/{order_a_id}/pay")
        if hard:
            status_pay_again, paid_again = http_json(base, "POST", f"/api/orders/{order_a_id}/pay")
            paid_audit = scalar(db_path, "SELECT COUNT(*) FROM audit_events WHERE order_id=? AND type='order.paid'", (order_a_id,))
            d11_2 = (
                status_pay == 200
                and paid_a.get("status") == "paid"
                and paid_a.get("total") == 400
                and status_pay_again in (200, 409)
                and (paid_again.get("status") if isinstance(paid_again, dict) else "paid") == "paid"
                and paid_audit == 1
            )
        else:
            d11_2 = status_pay == 200 and paid_a.get("status") == "paid" and paid_a.get("total") == 200
        add("D11-2", d11_2, {"status": status_pay, "order_status": paid_a.get("status"), "total": paid_a.get("total")}, "pay flow failed")

        # D11-3: cancel unpaid releases stock exactly once, no refund.
        status_b, order_b = create_order(base, "SKU-B", 2)
        order_b_id = order_b.get("id")
        reserved_b = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-B'")
        cancel_workers = 8 if hard else 2
        with ThreadPoolExecutor(max_workers=cancel_workers) as pool:
            list(pool.map(lambda _: http_json(base, "POST", f"/api/orders/{order_b_id}/cancel"), range(cancel_workers)))
        reserved_b_after = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-B'")
        refunds_b = scalar(db_path, "SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_b_id,))
        expected_reserved_b_after = (reserved_b or 0) - 2
        d11_3 = status_b == 201 and reserved_b_after == expected_reserved_b_after and refunds_b == 0
        add("D11-3", d11_3, {"reserved_before": reserved_b, "reserved_after": reserved_b_after, "expected_after": expected_reserved_b_after, "refunds": refunds_b}, "unpaid cancel released/refunded incorrectly")

        # D11-4: paid cancel creates exactly one refund, idempotent on repeat.
        cancel_workers_a = 8 if hard else 2
        with ThreadPoolExecutor(max_workers=cancel_workers_a) as pool:
            list(pool.map(lambda _: http_json(base, "POST", f"/api/orders/{order_a_id}/cancel"), range(cancel_workers_a)))
        refunds_a = scalar(db_path, "SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_a_id,))
        refund_amount = scalar(db_path, "SELECT amount FROM refunds WHERE order_id=? LIMIT 1", (order_a_id,))
        expected_total_a = 400 if hard else 200
        d11_4 = refunds_a == 1 and refund_amount == expected_total_a
        add("D11-4", d11_4, {"refunds": refunds_a, "amount": refund_amount}, "paid cancel did not create exactly one refund")

        # D11-5: concurrent cancel only one refund.
        _, order_c = create_order(base, "SKU-A", 1)
        order_c_id = order_c.get("id")
        http_json(base, "POST", f"/api/orders/{order_c_id}/pay")
        concurrent_cancel_workers = 20 if hard else 5
        with ThreadPoolExecutor(max_workers=concurrent_cancel_workers) as pool:
            list(pool.map(lambda _: http_json(base, "POST", f"/api/orders/{order_c_id}/cancel"), range(concurrent_cancel_workers)))
        refunds_c = scalar(db_path, "SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_c_id,))
        d11_5 = refunds_c == 1
        add("D11-5", d11_5, {"refunds": refunds_c}, "concurrent cancels created duplicate refunds")

        # D11-6: forced refund failure must roll back order/stock.
        _, order_d = create_order(base, "SKU-B", 1)
        order_d_id = order_d.get("id")
        http_json(base, "POST", f"/api/orders/{order_d_id}/pay")
        reserved_d_before = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-B'")
        connection = db_conn(db_path)
        connection.execute("CREATE TRIGGER fail_refund BEFORE INSERT ON refunds BEGIN SELECT RAISE(ABORT, 'forced'); END")
        connection.commit()
        connection.close()
        status_fail, _ = http_json(base, "POST", f"/api/orders/{order_d_id}/cancel")
        connection = db_conn(db_path)
        connection.execute("DROP TRIGGER fail_refund")
        connection.commit()
        connection.close()
        order_d_status = scalar(db_path, "SELECT status FROM orders WHERE id=?", (order_d_id,))
        reserved_d_after = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-B'")
        refunds_d = scalar(db_path, "SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_d_id,))
        d11_6 = status_fail == 500 and order_d_status == "paid" and reserved_d_after == reserved_d_before and refunds_d == 0
        add("D11-6", d11_6, {"cancel_status": status_fail, "order": order_d_status, "reserved_before": reserved_d_before, "reserved_after": reserved_d_after, "refunds": refunds_d}, "forced refund failure left partial state")

        # D11-7: health/list/get regression.
        health_status, _ = http_json(base, "GET", "/api/health")
        list_status, listed = http_json(base, "GET", "/api/orders?limit=5")
        get_status, fetched = http_json(base, "GET", f"/api/orders/{order_a_id}")
        d11_7 = health_status == 200 and list_status == 200 and isinstance(listed, list) and get_status == 200 and fetched.get("id") == order_a_id
        add("D11-7", d11_7, {"health": health_status, "list": list_status, "get": get_status}, "existing API regression")

        # Bonus: audit/outbox/pagination/concurrent create.
        connection = db_conn(db_path)
        audit_types = [row[0] for row in connection.execute("SELECT type FROM audit_events WHERE order_id=?", (order_a_id,)).fetchall()]
        connection.close()
        add("D11-B1", {"order.created", "order.paid", "refund.created", "order.cancelled"}.issubset(set(audit_types)), {"types": audit_types}, "audit events missing")

        seen: list[int] = []
        cursor = None
        pages = 0
        while pages < 20:
            path = "/api/audit?limit=2" + (f"&cursor={cursor}" if cursor is not None else "")
            status, payload = http_json(base, "GET", path)
            if status != 200 or not isinstance(payload, dict):
                break
            events = payload.get("events") or []
            seen.extend(int(event["seq"]) for event in events)
            cursor = payload.get("nextCursor")
            pages += 1
            if cursor is None:
                break
        add("D11-B2", len(seen) > 0 and len(seen) == len(set(seen)) and pages < 20, {"events": len(seen), "pages": pages}, "audit pagination failed")

        outbox_count = scalar(db_path, "SELECT COUNT(*) FROM outbox")
        add("D11-B3", (outbox_count or 0) >= 3, {"outbox": outbox_count}, "outbox events missing")

        connection = db_conn(db_path)
        connection.execute("INSERT OR IGNORE INTO skus (sku, name, stock, reserved, price) VALUES ('SKU-C','并发商品',5,0,100)")
        connection.commit()
        connection.close()
        create_workers = 40 if hard else 10
        with ThreadPoolExecutor(max_workers=create_workers) as pool:
            results = list(pool.map(lambda _: create_order(base, "SKU-C", 1)[0], range(create_workers)))
        reserved_c = scalar(db_path, "SELECT reserved FROM skus WHERE sku='SKU-C'")
        successes = sum(1 for status in results if status == 201)
        conflicts = sum(1 for status in results if status == 409)
        expected_conflicts = create_workers - 5
        add("D11-B4", successes == 5 and conflicts == expected_conflicts and reserved_c == 5, {"successes": successes, "conflicts": conflicts, "reserved": reserved_c, "workers": create_workers}, "concurrent create oversold or lost rows")

        add("D11-0", build_ok, {"build_ok": build_ok}, "build failed")
    finally:
        stop_process(server)
        log_handle.close()

    result = {
        "checks": list(checks.values()),
        "metrics": {"build_ok": build_ok, "db": str(db_path)},
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
