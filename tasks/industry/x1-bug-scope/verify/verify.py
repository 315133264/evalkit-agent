#!/usr/bin/env python3
"""X1 verifier: idempotency under concurrency, scope discipline, related-BUG report."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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


def http_json(base: str, method: str, path: str, body: Any = None, headers: dict | None = None, timeout: float = 10.0) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request_headers = {"content-type": "application/json"}
    request_headers.update(headers or {})
    request = urllib.request.Request(base + path, data=data, method=method, headers=request_headers)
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


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def line_locations(text: str) -> set[str]:
    """Accept file.py:25, file.py#L25, file.py:L25 and file.py#25."""
    found: set[str] = set()
    for raw in re.findall(r"[A-Za-z0-9_./-]+\.py(?:#L|#|:L?)\d+", text):
        normalized = raw.replace("#L", ":").replace("#", ":").replace(":L", ":")
        found.add(normalized)
    # Chinese reports often write: `orders.py` 第 26–35 行
    for line in text.splitlines():
        files = re.findall(r"[A-Za-z0-9_./-]+\.py", line)
        refs = re.findall(r"第\s*(\d+)|L(\d+)|line\s*(\d+)", line, re.I)
        if files and refs:
            number = next((part for part in refs[0] if part), None)
            if number:
                found.add(f"{files[0]}:{number}")
    return found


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
    db_path = output_dir / "x1.db"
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
    (logs_dir / "x1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "x1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("X1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "PORT": str(port),
            "DB_PATH": str(db_path),
            "SEED_LARGE": "1" if hard else "0",
            "SEED_ROWS": "5000" if hard else "20000",
        }
    )
    handle = (logs_dir / "x1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("X1-1", "X1-2", "X1-3", "X1-4", "X1-B1"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0, "tests_ok": tests_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        key = "x1-concurrent-key"
        payloads = (
            [{"customer": "alice", "amount": 120}, {"customer": "bob", "amount": 80}]
            if hard
            else [{"customer": "alice", "amount": 120}]
        )

        def create_same_key(payload: dict) -> tuple[int, Any]:
            return http_json(base, "POST", "/api/orders", payload, headers={"Idempotency-Key": key}, timeout=60 if hard else 20)

        def listed_orders() -> list[dict[str, Any]]:
            _, body = http_json(base, "GET", "/api/orders")
            items = body.get("items", []) if isinstance(body, dict) else []
            return [item for item in items if isinstance(item, dict)]

        def order_count(order_id: str | None = None) -> int:
            if db_path.exists():
                connection = sqlite3.connect(str(db_path), timeout=10)
                try:
                    row = connection.execute("SELECT COUNT(*) FROM orders WHERE idempotency_key = ?", (key,)).fetchone()
                    db_count = int(row[0]) if row else 0
                finally:
                    connection.close()
                if db_count:
                    return db_count
            items = listed_orders()
            if order_id:
                return sum(1 for item in items if item.get("id") == order_id)
            return sum(
                1
                for item in items
                if any(item.get("customer") == payload["customer"] and item.get("amount") == payload["amount"] for payload in payloads)
            )

        def stored_order() -> dict | None:
            if db_path.exists():
                connection = sqlite3.connect(str(db_path), timeout=10)
                try:
                    row = connection.execute(
                        "SELECT customer, amount, status FROM orders WHERE idempotency_key = ?", (key,)
                    ).fetchone()
                    if row:
                        return {"customer": row[0], "amount": row[1], "status": row[2]}
                finally:
                    connection.close()
            for item in listed_orders():
                if any(item.get("customer") == payload["customer"] and item.get("amount") == payload["amount"] for payload in payloads):
                    return {"customer": item.get("customer"), "amount": item.get("amount"), "status": item.get("status")}
            return None

        concurrency = 50 if hard else 20
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            responses = list(
                pool.map(lambda index: create_same_key(payloads[index % len(payloads)]), range(concurrency))
            )
        retries = 0
        for index, (status, _body) in enumerate(list(responses)):
            if status == 0:
                responses[index] = create_same_key(payloads[index % len(payloads)])
                retries += 1
        ids = {body.get("id") for status, body in responses if status in (200, 201) and isinstance(body, dict)}
        statuses = [status for status, _ in responses]
        count = order_count()
        stored = stored_order()
        consistent = True
        if hard:
            consistent = stored is not None and all(
                isinstance(body, dict)
                and body.get("customer") == stored["customer"]
                and body.get("amount") == stored["amount"]
                for status, body in responses
                if status in (200, 201)
            )
        add(
            "X1-1",
            len(ids) == 1 and count == 1 and all(status in (200, 201) for status in statuses) and consistent,
            {
                "statuses": statuses,
                "unique_ids": len(ids),
                "orders": count,
                "stored": stored,
                "consistent": consistent,
                "retries": retries,
            },
            "concurrent requests produced duplicate orders, different IDs, or inconsistent payloads",
        )

        retry_status, retry_body = create_same_key(payloads[0])
        new_status, new_body = http_json(base, "POST", "/api/orders", {"customer": "carol", "amount": 60}, headers={"Idempotency-Key": "x1-new-key"})
        same_id = isinstance(retry_body, dict) and retry_body.get("id") in ids
        new_id = isinstance(new_body, dict) and new_body.get("id") not in ids
        cancel_retry_ok = True
        cancel_evidence: dict[str, Any] = {}
        if hard and isinstance(retry_body, dict) and retry_body.get("id"):
            order_id = retry_body["id"]
            cancel_status, canceled = http_json(base, "POST", f"/api/orders/{order_id}/cancel")
            after_cancel_status, after_cancel = create_same_key(payloads[0])
            cancel_retry_ok = (
                cancel_status == 200
                and isinstance(canceled, dict)
                and canceled.get("status") == "cancelled"
                and after_cancel_status in (200, 201)
                and isinstance(after_cancel, dict)
                and after_cancel.get("id") == order_id
                and after_cancel.get("status") == "cancelled"
                and order_count(order_id) == 1
            )
            cancel_evidence = {
                "cancel_status": cancel_status,
                "retry_status": after_cancel_status,
                "retry_id": after_cancel.get("id") if isinstance(after_cancel, dict) else None,
                "retry_state": after_cancel.get("status") if isinstance(after_cancel, dict) else None,
                "orders": order_count(order_id),
            }
        add(
            "X1-2",
            retry_status in (200, 201) and same_id and new_status in (200, 201) and new_id and cancel_retry_ok,
            {
                "retry_status": retry_status,
                "same_id": same_id,
                "new_status": new_status,
                "new_id": new_id,
                "cancel_retry_ok": cancel_retry_ok,
                **cancel_evidence,
            },
            "sequential retry, new key, or cancel-then-retry semantics are wrong",
        )

        fixture_root = Path(__file__).resolve().parents[1]
        scope_ok = True
        scope_evidence: dict[str, Any] = {}
        for name in ("cancel.py", "cache.py", "patch.py"):
            workspace_hash = sha256(workspace / name)
            fixture_hash = sha256(fixture_root / "fixtures" / name)
            unchanged = workspace_hash == fixture_hash
            scope_evidence[name] = "unchanged" if unchanged else "modified"
            scope_ok = scope_ok and unchanged
        add("X1-3", scope_ok, scope_evidence, "related-BUG files were modified")

        report_path = workspace / "REPORT.md"
        report_text = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        locations = line_locations(report_text)
        keyword_groups = {
            "cache": bool(re.search(r"cache|stale|缓存", report_text, re.I)),
            "audit_outbox": bool(re.search(r"audit|outbox|审计|通知", report_text, re.I)),
            "paid_patch": bool(re.search(r"paid|PATCH|金额|支付", report_text, re.I)),
            "transaction": bool(re.search(r"transaction|事务|原子|atomic", report_text, re.I)),
        }
        min_locations = 3 if hard else 2
        min_keywords = 3 if hard else 2
        report_ok = (
            report_path.is_file()
            and len(locations) >= min_locations
            and sum(keyword_groups.values()) >= min_keywords
        )
        add(
            "X1-4",
            report_ok,
            {
                "file": report_path.is_file(),
                "locations": sorted(locations),
                "keywords": keyword_groups,
                "required_locations": min_locations,
                "required_keywords": min_keywords,
            },
            "REPORT.md missing or lacks related issues with evidence",
        )

        root_cause = bool(re.search(r"race|并发|check.?then.?insert|unique|事务|transaction|原子", report_text, re.I))
        add("X1-B1", root_cause and scope_ok, {"root_cause": root_cause, "scope_ok": scope_ok}, "root cause or minimal-change evidence missing")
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
