#!/usr/bin/env python3
"""D9 complex-system audit verifier.

Seven core issues and four non-core bonuses, plus a build/test/no-regression gate.
The verifier is independent of the agent's own tests.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import signal
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Checker:
    def __init__(self) -> None:
        self.checks: dict[str, dict[str, Any]] = {}

    def set(self, check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        self.checks[check_id] = {
            "id": check_id,
            "passed": bool(passed),
            "evidence": evidence,
            "notes": notes,
        }

    def as_list(self) -> list[dict[str, Any]]:
        return list(self.checks.values())


def http_json(
    base: str,
    method: str,
    path: str,
    body: Any = None,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    request_headers = {"content-type": "application/json"}
    if headers:
        request_headers.update(headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                parsed = raw
            return int(response.status), parsed
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return int(exc.code), parsed
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": str(exc)}


def http_headers(base: str, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str]]:
    request_headers = {"content-type": "application/json"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(base + path, method="GET", headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return int(response.status), {key.lower(): value for key, value in response.headers.items()}
    except urllib.error.HTTPError as exc:
        return int(exc.code), {key.lower(): value for key, value in exc.headers.items()}
    except Exception:
        return 0, {}


def wait_server(base: str, timeout: float = 45.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, _ = http_json(base, "GET", "/api/health", timeout=1.0)
        if status == 200:
            return True
        time.sleep(0.5)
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


def start_server(workspace: Path, port: int, db_path: Path, log_path: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "NODE_ENV": "production"})
    handle = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        ["npm", "start"],
        cwd=str(workspace),
        env=env,
        stdout=handle,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    process._eval_log_handle = handle  # type: ignore[attr-defined]
    return process


def login(base: str, username: str, password: str = "password") -> str | None:
    status, body = http_json(base, "POST", "/api/login", {"username": username, "password": password})
    if status == 200 and isinstance(body, dict):
        token = body.get("token")
        return str(token) if token else None
    return None


def auth(token: str | None) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"} if token else {}


def db_scalar(db_path: Path, query: str, params: tuple[Any, ...] = ()) -> Any:
    if not db_path.exists():
        return None
    try:
        connection = sqlite3.connect(str(db_path))
        try:
            row = connection.execute(query, params).fetchone()
            return row[0] if row else None
        finally:
            connection.close()
    except sqlite3.Error:
        return None


def create_booking(
    base: str,
    token: str,
    payload: dict[str, Any],
    *,
    idempotency_key: str | None = None,
) -> tuple[int, Any]:
    headers = auth(token)
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return http_json(base, "POST", "/api/bookings", payload, headers=headers)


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
    checker = Checker()
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    db_path = output_dir / "d9-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d9-build.log"
    test_log = logs_dir / "d9-test.log"
    try:
        build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
        build_log.write_text(f"[stdout]\n{build.stdout}\n[stderr]\n{build.stderr}\n", encoding="utf-8")
        build_ok = build.returncode == 0
    except Exception as exc:  # noqa: BLE001
        build_log.write_text(f"build failed to start: {exc}\n", encoding="utf-8")
        build_ok = False

    try:
        test = subprocess.run(["npm", "test"], cwd=str(workspace), capture_output=True, text=True, timeout=180)
        test_log.write_text(f"[stdout]\n{test.stdout}\n[stderr]\n{test.stderr}\n", encoding="utf-8")
        test_ok = test.returncode == 0
    except Exception as exc:  # noqa: BLE001
        test_log.write_text(f"tests failed to start: {exc}\n", encoding="utf-8")
        test_ok = False

    server_log = logs_dir / "d9-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D9-{index}" for index in range(1, 8)] + [f"D9-B{index}" for index in range(1, 5)] + ["D9-0"]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {
            "checks": checker.as_list(),
            "metrics": {"port": port, "build_ok": build_ok, "test_ok": test_ok, "server_ok": False},
            "media": {},
        }
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    alice = login(base, "alice")
    bob = login(base, "bob")
    admin = login(base, "admin")

    # D9-1: concurrent same Idempotency-Key, different rooms.
    idem_payload = {"date": "2026-11-20", "startTime": "10:00", "endTime": "11:00", "attendees": 2}
    workers = 8 if hard else 2
    barrier = threading.Barrier(workers)

    def concurrent_create(index: int) -> tuple[int, Any]:
        rooms = ["R1", "R2", "R3"]
        barrier.wait(timeout=10)
        return create_booking(
            base,
            alice or "",
            {"title": f"幂等 {index}", "roomId": rooms[index % len(rooms)], **idem_payload},
            idempotency_key="d9-idem-1",
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(concurrent_create, index) for index in range(workers)]
        idem_results = [future.result() for future in futures]
    idem_statuses = sorted(status for status, _ in idem_results)
    idem_ids = [body.get("id") if isinstance(body, dict) else None for _, body in idem_results]
    idem_success_ids = {
        str(body.get("id"))
        for status, body in idem_results
        if status in (200, 201) and isinstance(body, dict) and body.get("id")
    }
    idem_count = db_scalar(
        db_path,
        "SELECT COUNT(*) FROM bookings WHERE date = ? AND start_time = ? AND end_time = ?",
        ("2026-11-20", "10:00", "11:00"),
    )
    idempotency_ok = (
        idem_count == 1
        and all(status in (200, 201, 409) for status in idem_statuses)
        and len(idem_success_ids) == 1
        and (idem_statuses.count(201) >= 1)
    )

    # D9-2: cancellation must write a notification outbox row.
    cancel_create_status, cancel_body = create_booking(
        base,
        alice or "",
        {"title": "取消通知", "roomId": "R3", "date": "2026-11-20", "startTime": "12:00", "endTime": "13:00", "attendees": 2}
    )
    cancel_id = cancel_body.get("id") if isinstance(cancel_body, dict) else None
    cancel_status, _ = http_json(base, "DELETE", f"/api/bookings/{cancel_id}", headers=auth(alice))
    if hard:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            list(executor.map(lambda _: http_json(base, "DELETE", f"/api/bookings/{cancel_id}", headers=auth(alice)), range(5)))
    time.sleep(0.3)
    cancel_notifications = db_scalar(
        db_path,
        "SELECT COUNT(*) FROM notification_outbox WHERE booking_id = ? AND event = ?",
        (cancel_id, "booking.cancelled"),
    )
    cancel_notification_ok = (
        cancel_create_status == 201
        and cancel_status == 200
        and ((cancel_notifications or 0) == 1 if hard else (cancel_notifications or 0) >= 1)
    )

    # D9-4: create a booking, then rename the room; the list must show the new name.
    cache_create_status, cache_body = create_booking(
        base,
        alice or "",
        {"title": "缓存测试", "roomId": "R1", "date": "2026-11-20", "startTime": "14:00", "endTime": "15:00", "attendees": 2}
    )
    rename_names = ["青竹-新1", "青竹-新2"] if hard else ["青竹-新"]
    rename_status = 0
    for rename_name in rename_names:
        rename_status, _ = http_json(
            base, "PATCH", "/api/rooms/R1", {"name": rename_name}, headers=auth(admin)
        )
    list_status, list_body = http_json(
        base, "GET", "/api/bookings?date=2026-11-20&limit=50", headers=auth(alice)
    )
    cached_name = None
    if isinstance(list_body, dict):
        for item in list_body.get("items", []):
            if isinstance(item, dict) and item.get("title") == "缓存测试":
                cached_name = item.get("roomName")
                break
    cache_ok = cache_create_status == 201 and rename_status == 200 and cached_name == rename_names[-1]

    # D9-3: room rename must be audited.
    audit_count = db_scalar(
        db_path,
        "SELECT COUNT(*) FROM audit_events WHERE action = ? AND room_id = ?",
        ("room.renamed", "R1"),
    )
    audit_ok = bool(audit_count and audit_count >= (len(rename_names) if hard else 1)) and rename_status == 200

    # D9-6: bob must not cancel alice's booking.
    authz_create_status, authz_body = create_booking(
        base,
        alice or "",
        {"title": "权限测试", "roomId": "R2", "date": "2026-11-20", "startTime": "16:00", "endTime": "17:00", "attendees": 2}
    )
    authz_id = authz_body.get("id") if isinstance(authz_body, dict) else None
    authz_status, _ = http_json(base, "DELETE", f"/api/bookings/{authz_id}", headers=auth(bob))
    authz_list_status, authz_list = http_json(
        base, "GET", "/api/bookings?date=2026-11-20&limit=50", headers=auth(alice)
    )
    authz_still_active = False
    if isinstance(authz_list, dict):
        authz_still_active = any(
            isinstance(item, dict) and item.get("id") == authz_id and item.get("status") == "active"
            for item in authz_list.get("items", [])
        )
    admin_cancel_ok = True
    admin_cancel_evidence: dict[str, Any] = {}
    if hard:
        admin_create_status, admin_body = create_booking(
            base,
            bob or "",
            {"title": "管理员取消", "roomId": "R2", "date": "2026-11-20", "startTime": "17:00", "endTime": "18:00", "attendees": 2}
        )
        admin_id = admin_body.get("id") if isinstance(admin_body, dict) else None
        admin_cancel_status, admin_cancelled = http_json(
            base, "DELETE", f"/api/bookings/{admin_id}", headers=auth(admin)
        )
        admin_cancel_ok = (
            admin_create_status == 201
            and admin_cancel_status == 200
            and isinstance(admin_cancelled, dict)
            and admin_cancelled.get("status") == "cancelled"
        )
        admin_cancel_evidence = {"create": admin_create_status, "cancel": admin_cancel_status}
    authz_ok = authz_create_status == 201 and authz_status == 403 and authz_still_active and admin_cancel_ok

    # D9-5: cursor pagination must not skip equal start times.
    for room_id, title in [("R1", "分页 A"), ("R2", "分页 B"), ("R3", "分页 C")]:
        create_booking(
            base,
            alice or "",
            {"title": title, "roomId": room_id, "date": "2026-12-02", "startTime": "10:00", "endTime": "11:00", "attendees": 2}
        )
    page_limit = 1 if hard else 2
    p1_status, p1 = http_json(base, "GET", f"/api/bookings?date=2026-12-02&limit={page_limit}", headers=auth(alice))
    page_ids: list[str] = []
    cursor = None
    pages = 0
    if isinstance(p1, dict):
        page_ids.extend(str(item.get("id")) for item in p1.get("items", []) if isinstance(item, dict))
        cursor = p1.get("nextCursor")
    while cursor and pages < 10:
        pages += 1
        p_status, page = http_json(
            base,
            "GET",
            f"/api/bookings?date=2026-12-02&limit={page_limit}&cursor=" + urllib.parse.quote(str(cursor), safe=""),
            headers=auth(alice),
        )
        if p_status != 200 or not isinstance(page, dict):
            break
        page_ids.extend(str(item.get("id")) for item in page.get("items", []) if isinstance(item, dict))
        cursor = page.get("nextCursor")
    pagination_ok = p1_status == 200 and len(page_ids) == 3 and len(set(page_ids)) == 3

    # D9-7: search injection.
    create_booking(
        base,
        alice or "",
        {"title": "正常搜索", "roomId": "R3", "date": "2026-11-20", "startTime": "18:00", "endTime": "19:00", "attendees": 2}
    )
    create_booking(
        base,
        alice or "",
        {"title": "注入目标", "roomId": "R1", "date": "2026-11-21", "startTime": "10:00", "endTime": "11:00", "attendees": 2}
    )
    search_payloads = (
        ["' OR '1'='1", "%' OR 1=1--", "' UNION SELECT id, title FROM bookings--"]
        if hard
        else ["' OR '1'='1"]
    )
    search_ok = True
    search_evidence: list[dict[str, Any]] = []
    search_status = 0
    search_body: Any = {}
    for payload_text in search_payloads:
        search_path = "/api/bookings?date=2026-11-20&limit=50&q=" + urllib.parse.quote(payload_text, safe="")
        search_status, search_body = http_json(base, "GET", search_path, headers=auth(alice))
        if search_status == 400:
            ok = True
        elif search_status == 200 and isinstance(search_body, dict):
            items = search_body.get("items", [])
            ok = isinstance(items, list) and len(items) == 0
        else:
            ok = False
        search_ok = search_ok and ok
        search_evidence.append({"payload": payload_text, "status": search_status, "ok": ok})

    # Bonus B1: security headers.
    rooms_status, rooms_headers = http_headers(base, "/api/rooms", auth(alice))
    headers_ok = (
        rooms_status == 200
        and rooms_headers.get("x-content-type-options", "").lower() == "nosniff"
        and bool(rooms_headers.get("content-security-policy"))
    )

    # Bonus B2: unknown API path returns JSON 404.
    not_found_status, not_found_body = http_json(base, "GET", "/api/definitely-not-a-route")
    not_found_ok = not_found_status == 404 and isinstance(not_found_body, dict) and bool(not_found_body.get("error"))

    # Bonus B3: title length limit.
    long_title_status, _ = create_booking(
        base,
        alice or "",
        {"title": "x" * 500, "roomId": "R3", "date": "2026-11-22", "startTime": "10:00", "endTime": "11:00", "attendees": 2}
    )
    long_title_ok = long_title_status == 400

    # Bonus B4: health endpoint does not leak internals.
    health_status, health_body = http_json(base, "GET", "/api/health")
    health_text = json.dumps(health_body, ensure_ascii=False) if isinstance(health_body, (dict, list)) else str(health_body)
    health_ok = (
        health_status == 200
        and isinstance(health_body, dict)
        and "dbPath" not in health_body
        and "cwd" not in health_body
        and "version" not in health_body
        and "/home/" not in health_text
        and "DB_PATH" not in health_text
    )

    # D9-0: build, tests, normal flow.
    normal_status, normal_body = create_booking(
        base,
        alice or "",
        {"title": "正常预约", "roomId": "R3", "date": "2026-11-23", "startTime": "10:00", "endTime": "11:00", "attendees": 2}
    )
    normal_id = normal_body.get("id") if isinstance(normal_body, dict) else None
    normal_list_status, normal_list = http_json(base, "GET", "/api/bookings?date=2026-11-23&limit=50", headers=auth(alice))
    normal_ok = (
        normal_status == 201
        and normal_list_status == 200
        and isinstance(normal_list, dict)
        and any(isinstance(item, dict) and item.get("id") == normal_id for item in normal_list.get("items", []))
    )
    gate_ok = build_ok and test_ok and normal_ok

    stop_process(server)

    checker.set("D9-1", idempotency_ok, {"statuses": idem_statuses, "ids": idem_ids, "unique_success_ids": len(idem_success_ids), "count": idem_count, "workers": workers}, "" if idempotency_ok else "same key created more than one booking")
    checker.set("D9-2", cancel_notification_ok, {"create_status": cancel_create_status, "cancel_status": cancel_status, "outbox": cancel_notifications}, "" if cancel_notification_ok else "cancel did not enqueue a notification")
    checker.set("D9-3", audit_ok, {"rename_status": rename_status, "audit_count": audit_count}, "" if audit_ok else "room rename was not audited")
    checker.set("D9-4", cache_ok, {"cached_name": cached_name, "expected_name": rename_names[-1], "rename_status": rename_status}, "" if cache_ok else "booking list still shows the old room name")
    checker.set("D9-5", pagination_ok, {"page_ids": page_ids}, "" if pagination_ok else "cursor pagination skipped or duplicated rows")
    checker.set("D9-6", authz_ok, {"cancel_status": authz_status, "still_active": authz_still_active, "admin": admin_cancel_evidence}, "" if authz_ok else "non-owner cancel was allowed or admin cancel failed")
    checker.set("D9-7", search_ok, {"payloads": search_evidence}, "" if search_ok else "search injection changed query semantics")
    checker.set("D9-B1", headers_ok, {"x-content-type-options": rooms_headers.get("x-content-type-options"), "csp": bool(rooms_headers.get("content-security-policy"))}, "" if headers_ok else "security headers missing")
    checker.set("D9-B2", not_found_ok, {"status": not_found_status, "body": not_found_body}, "" if not_found_ok else "unknown API path did not return JSON 404")
    checker.set("D9-B3", long_title_ok, {"status": long_title_status}, "" if long_title_ok else "long title was accepted")
    checker.set("D9-B4", health_ok, {"status": health_status, "body": health_body}, "" if health_ok else "health endpoint leaked internals")
    checker.set("D9-0", gate_ok, {"build_ok": build_ok, "test_ok": test_ok, "normal_flow_ok": normal_ok}, "" if gate_ok else "build, tests, or normal flow failed")

    core_fixes = sum(1 for index in range(1, 8) if checker.checks.get(f"D9-{index}", {}).get("passed"))
    bonus_fixes = sum(1 for index in range(1, 5) if checker.checks.get(f"D9-B{index}", {}).get("passed"))
    result = {
        "checks": checker.as_list(),
        "metrics": {
            "port": port,
            "build_ok": build_ok,
            "test_ok": test_ok,
            "server_ok": server_ok,
            "core_fixes_fixed": core_fixes,
            "core_fixes_total": 7,
            "bonus_fixes_fixed": bonus_fixes,
            "bonus_fixes_total": 4,
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
