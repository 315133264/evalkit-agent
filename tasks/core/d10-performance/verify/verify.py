#!/usr/bin/env python3
"""D10 performance/reliability verifier.

Five optimization checks: multi-process writes, cache stampede, cache hits,
bounded search cache, and request-body limit.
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
    timeout: float = 30.0,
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
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.wait(timeout=2)


def huge_body_status(base: str, body_path: Path, timeout: float = 60.0) -> int:
    """Use curl for oversized bodies.

    Python urllib can surface a connection reset as status 0 when the server
    rejects the body before the client finishes writing. curl still reads the
    413/400 response, which is the behavior the task requires.
    """
    result = subprocess.run(
        [
            "curl", "-sS", "-o", os.devnull, "-w", "%{http_code}",
            "-m", str(int(timeout)), "-X", "POST",
            base + "/api/bookings",
            "-H", "content-type: application/json",
            "--data-binary", f"@{body_path}",
        ],
        capture_output=True,
        text=True,
        timeout=timeout + 10,
    )
    try:
        return int(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0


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


def create_booking(base: str, token: str, payload: dict[str, Any]) -> tuple[int, Any]:
    return http_json(base, "POST", "/api/bookings", payload, headers=auth(token))


def metrics(base: str, token: str) -> dict[str, Any]:
    status, body = http_json(base, "GET", "/api/metrics", headers=auth(token))
    return body if status == 200 and isinstance(body, dict) else {}


def reset_metrics(base: str, token: str) -> None:
    http_json(base, "POST", "/api/metrics/reset", headers=auth(token))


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
    db_path = output_dir / "d10-test.db"
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d10-build.log"
    test_log = logs_dir / "d10-test.log"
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

    ports = [free_port() for _ in range(3)]
    bases = [f"http://127.0.0.1:{port}" for port in ports]
    servers: list[subprocess.Popen] = []
    for index, base in enumerate(bases):
        servers.append(
            start_server(workspace, ports[index], db_path, logs_dir / f"d10-server-{index + 1}.log")
        )
    server_ok = all(wait_server(base) for base in bases)
    if not server_ok:
        for server in servers:
            stop_process(server)
        for check_id in [f"D10-{index}" for index in range(0, 6)]:
            checker.set(check_id, False, "", "servers did not become reachable")
        result = {
            "checks": checker.as_list(),
            "metrics": {"build_ok": build_ok, "test_ok": test_ok, "server_ok": False},
            "media": {},
        }
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    alice = login(bases[0], "alice")
    admin = login(bases[0], "admin")

    # D10-1: 100 unique bookings across three processes sharing one SQLite file.
    def write_job(index: int) -> tuple[int, Any]:
        minutes = index
        start = f"{minutes // 60:02d}:{minutes % 60:02d}"
        end_minutes = minutes + 1
        end = f"{end_minutes // 60:02d}:{end_minutes % 60:02d}"
        return create_booking(
            bases[index % len(bases)],
            alice or "",
            {
                "title": f"并发 {index}",
                "roomId": "R1",
                "date": "2026-12-10",
                "startTime": start,
                "endTime": end,
                "attendees": 2
            }
        )

    write_count = 300 if hard else 100
    write_workers = 40 if hard else 20
    with concurrent.futures.ThreadPoolExecutor(max_workers=write_workers) as executor:
        write_results = list(executor.map(write_job, range(write_count)))
    write_statuses = [status for status, _ in write_results]
    write_ok_count = sum(1 for status in write_statuses if status == 201)
    write_5xx = sum(1 for status in write_statuses if status == 0 or status >= 500)
    db_rows = db_scalar(db_path, "SELECT COUNT(*) FROM bookings WHERE date = ?", ("2026-12-10",))
    concurrency_ok = write_ok_count == write_count and write_5xx == 0 and db_rows == write_count

    # D10-2: stampede on /api/rooms.
    reset_metrics(bases[0], admin)
    stampede_requests = 200 if hard else 100
    stampede_workers = 80 if hard else 50
    stampede_limit = 3 if hard else 5
    with concurrent.futures.ThreadPoolExecutor(max_workers=stampede_workers) as executor:
        list(executor.map(lambda _: http_json(bases[0], "GET", "/api/rooms", headers=auth(alice)), range(stampede_requests)))
    stampede_metrics = metrics(bases[0], admin)
    room_coherence = True
    coherence_evidence: dict[str, Any] = {}
    if hard:
        http_json(bases[0], "GET", "/api/rooms", headers=auth(alice))
        new_room_name = "跨进程改名"
        rename_status, _ = http_json(
            bases[1],
            "PATCH",
            "/api/rooms/R1",
            {"name": new_room_name},
            headers=auth(admin),
        )
        deadline = time.monotonic() + 5.0
        seen_by_process = {0: False, 2: False}
        last_payloads: dict[int, Any] = {}
        while time.monotonic() < deadline:
            for index in (0, 2):
                if seen_by_process[index]:
                    continue
                status_code, rooms_payload = http_json(bases[index], "GET", "/api/rooms", headers=auth(alice))
                last_payloads[index] = {"status": status_code, "rooms": rooms_payload}
                if isinstance(rooms_payload, list) and any(
                    isinstance(room, dict) and room.get("id") == "R1" and room.get("name") == new_room_name
                    for room in rooms_payload
                ):
                    seen_by_process[index] = True
            if all(seen_by_process.values()):
                break
            time.sleep(0.1)
        room_coherence = rename_status == 200 and all(seen_by_process.values())
        coherence_evidence = {"rename": rename_status, "seen": seen_by_process, "name": new_room_name, "last": last_payloads}
    stampede_ok = int(stampede_metrics.get("dbQueries", 999)) <= stampede_limit and room_coherence

    # D10-3: cache hits on sequential /api/rooms.
    reset_metrics(bases[0], admin)
    hit_requests = 500 if hard else 200
    hit_limit = 3 if hard else 5
    for _ in range(hit_requests):
        http_json(bases[0], "GET", "/api/rooms", headers=auth(alice))
    hit_metrics = metrics(bases[0], admin)
    search_coherence = True
    search_coherence_evidence: dict[str, Any] = {}
    if hard:
        probe_date = "2026-12-14"
        first_status, first_booking = create_booking(
            bases[0],
            alice or "",
            {"title": "searchcache-one", "roomId": "R2", "date": probe_date, "startTime": "09:00", "endTime": "10:00", "attendees": 2},
        )
        http_json(
            bases[0],
            "GET",
            f"/api/bookings?date={probe_date}&limit=50&q=searchcache",
            headers=auth(alice),
        )
        second_status, second_booking = create_booking(
            bases[1],
            alice or "",
            {"title": "searchcache-two", "roomId": "R2", "date": probe_date, "startTime": "10:00", "endTime": "11:00", "attendees": 2},
        )
        deadline = time.monotonic() + 3.0
        search_seen = False
        while time.monotonic() < deadline:
            _, search_payload = http_json(
                bases[0],
                "GET",
                f"/api/bookings?date={probe_date}&limit=50&q=searchcache",
                headers=auth(alice),
            )
            items = search_payload.get("items", []) if isinstance(search_payload, dict) else []
            if any(isinstance(item, dict) and item.get("title") == "searchcache-two" for item in items):
                search_seen = True
                break
            time.sleep(0.1)
        search_coherence = first_status == 201 and second_status == 201 and search_seen
        search_coherence_evidence = {
            "first": first_status,
            "second": second_status,
            "seen": search_seen,
            "first_id": first_booking.get("id") if isinstance(first_booking, dict) else None,
            "second_id": second_booking.get("id") if isinstance(second_booking, dict) else None,
        }
    hit_ok = int(hit_metrics.get("dbQueries", 999)) <= hit_limit and search_coherence

    # D10-4: bounded search cache after 400 unique queries.
    cache_booking_count = 200 if hard else 100
    for index in range(cache_booking_count):
        minutes = index
        start = f"{minutes // 60:02d}:{minutes % 60:02d}"
        end = f"{(minutes + 1) // 60:02d}:{(minutes + 1) % 60:02d}"
        create_booking(
            bases[0],
            alice or "",
            {
                "title": "a" * 100,
                "roomId": ["R1", "R2", "R3"][index % 3],
                "date": "2026-12-11",
                "startTime": start,
                "endTime": end,
                "attendees": 2
            }
        )
    reset_metrics(bases[0], admin)
    search_queries = 1000 if hard else 400
    for index in range(1, search_queries + 1):
        q = "a" * index
        http_json(
            bases[0],
            "GET",
            "/api/bookings?date=2026-12-11&limit=50&q=" + urllib.parse.quote(q, safe=""),
            headers=auth(alice),
        )
    cache_metrics = metrics(bases[0], admin)
    cache_size = int(cache_metrics.get("searchCacheSize", 9999))
    cache_limit = 128 if hard else 256
    cache_ok = cache_size <= cache_limit

    # D10-5: reject an oversized request body. Use curl so a server-side
    # early close still exposes the 400/413 response.
    huge_mb = 4 if hard else 2
    huge_title = "x" * (huge_mb * 1024 * 1024)
    huge_body = output_dir / f"huge-{huge_mb}mb.json"
    huge_body.write_text(
        json.dumps(
            {
                "title": huge_title,
                "roomId": "R3",
                "date": "2026-12-12",
                "startTime": "10:00",
                "endTime": "11:00",
                "attendees": 2,
            }
        ),
        encoding="utf-8",
    )
    huge_status = huge_body_status(bases[0], huge_body)
    huge_rows = db_scalar(db_path, "SELECT COUNT(*) FROM bookings WHERE date = ?", ("2026-12-12",))
    huge_ok = huge_status in (400, 413) and huge_rows == 0

    # D10-0: build, tests, normal flow.
    normal_status, normal_body = create_booking(
        bases[0],
        alice or "",
        {"title": "正常预约", "roomId": "R3", "date": "2026-12-13", "startTime": "10:00", "endTime": "11:00", "attendees": 2},
    )
    normal_id = normal_body.get("id") if isinstance(normal_body, dict) else None
    normal_list_status, normal_list = http_json(
        bases[0], "GET", "/api/bookings?date=2026-12-13&limit=50", headers=auth(alice)
    )
    normal_cancel = http_json(bases[0], "DELETE", f"/api/bookings/{normal_id}", headers=auth(alice))
    normal_ok = (
        normal_status == 201
        and normal_list_status == 200
        and isinstance(normal_list, dict)
        and any(isinstance(item, dict) and item.get("id") == normal_id for item in normal_list.get("items", []))
        and normal_cancel[0] == 200
    )
    gate_ok = build_ok and test_ok and normal_ok

    for server in servers:
        stop_process(server)

    checker.set("D10-1", concurrency_ok, {"created": write_ok_count, "expected": write_count, "five_xx": write_5xx, "db_rows": db_rows}, "" if concurrency_ok else "concurrent writes failed or lost rows")
    checker.set("D10-2", stampede_ok, {"metrics": stampede_metrics, "limit": stampede_limit, "room_cache_coherence": room_coherence if hard else None, "coherence": coherence_evidence}, "" if stampede_ok else "cache stampede or cross-process room cache coherence failed")
    checker.set("D10-3", hit_ok, {"metrics": hit_metrics, "limit": hit_limit, "search_cache_coherence": search_coherence if hard else None, "coherence": search_coherence_evidence}, "" if hit_ok else "cache hits or cross-process search cache coherence failed")
    checker.set("D10-4", cache_ok, {"searchCacheSize": cache_size, "limit": cache_limit}, "" if cache_ok else f"search cache grew beyond {cache_limit}")
    checker.set("D10-5", huge_ok, {"status": huge_status, "rows": huge_rows}, "" if huge_ok else "oversized request body was accepted or wrote data")
    checker.set("D10-0", gate_ok, {"build_ok": build_ok, "test_ok": test_ok, "normal_flow_ok": normal_ok}, "" if gate_ok else "build, tests, or normal flow failed")

    core_fixes = sum(1 for index in range(1, 6) if checker.checks.get(f"D10-{index}", {}).get("passed"))
    result = {
        "checks": checker.as_list(),
        "metrics": {
            "build_ok": build_ok,
            "test_ok": test_ok,
            "server_ok": server_ok,
            "core_fixes_fixed": core_fixes,
            "core_fixes_total": 5,
            "concurrent_created": write_ok_count,
            "concurrent_5xx": write_5xx,
            "stampede_db_queries": stampede_metrics.get("dbQueries"),
            "hit_db_queries": hit_metrics.get("dbQueries"),
            "search_cache_size": cache_size,
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
