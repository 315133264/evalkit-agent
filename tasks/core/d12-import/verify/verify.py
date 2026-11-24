#!/usr/bin/env python3
"""D12 batch import / pagination / search verifier."""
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


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 30.0) -> tuple[int, Any]:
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


def scalar(path: Path, sql: str, params: tuple[Any, ...] = ()) -> Any:
    connection = sqlite3.connect(str(path), timeout=10)
    try:
        row = connection.execute(sql, params).fetchone()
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
    db_path = output_dir / "d12.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
    (logs_dir / "d12-build.log").write_text(build.stdout + "\n" + build.stderr, encoding="utf-8")
    build_ok = build.returncode == 0
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "NODE_ENV": "production"})
    handle = (logs_dir / "d12-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(["npm", "start"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    if not wait_server(base):
        stop_process(server); handle.close()
        for index in range(0, 7):
            add(f"D12-{index}", False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        types = ["purchase", "refund", "view", "signup"]
        row_count = 200000 if hard else 100000
        import_limit = 5.0 if hard else 2.5
        rows = [{"type": types[index % len(types)], "amount": index % 500, "payload": {"i": index}} for index in range(row_count)]
        started = time.monotonic()
        status_import, imported = http_json(base, "POST", "/api/import", {"rows": rows, "idempotencyKey": f"bulk-{row_count}"}, timeout=300)
        elapsed = time.monotonic() - started
        count_100k = scalar(db_path, "SELECT COUNT(*) FROM events")
        d12_1 = status_import == 201 and count_100k == row_count and elapsed <= import_limit
        add("D12-1", d12_1, {"status": status_import, "rows": count_100k, "expected": row_count, "seconds": round(elapsed, 3), "limit": import_limit}, "bulk import missing rows or too slow")

        before = scalar(db_path, "SELECT COUNT(*) FROM events")
        bad_count = 1000 if hard else 100
        bad_rows = [{"type": "purchase", "amount": 1} for _ in range(bad_count)] + [{"type": "purchase", "amount": -1}]
        status_bad, _ = http_json(base, "POST", "/api/import", {"rows": bad_rows, "idempotencyKey": "bad-batch"})
        after_bad = scalar(db_path, "SELECT COUNT(*) FROM events")
        d12_2 = status_bad == 400 and before == after_bad
        add("D12-2", d12_2, {"status": status_bad, "before": before, "after": after_bad}, "invalid batch was partially written")

        if hard:
            seen_seq: list[int] = []
            cursor = None
            page_statuses: list[int] = []
            for _ in range(5):
                suffix = f"&cursor={cursor}" if cursor is not None else ""
                status_page, page = http_json(base, "GET", f"/api/events?limit=1{suffix}")
                page_statuses.append(status_page)
                events_page = page.get("events", []) if isinstance(page, dict) else []
                seen_seq.extend(int(event["seq"]) for event in events_page if isinstance(event, dict) and "seq" in event)
                cursor = page.get("nextCursor") if isinstance(page, dict) else None
                if cursor is None:
                    break
            d12_3 = (
                all(status == 200 for status in page_statuses)
                and len(seen_seq) == 5
                and len(set(seen_seq)) == 5
                and seen_seq == sorted(seen_seq)
            )
            pagination_evidence = {"statuses": page_statuses, "seq": seen_seq, "mode": "hard-limit-1"}
        else:
            status_page1, page1 = http_json(base, "GET", "/api/events?limit=100")
            events1 = page1.get("events", []) if isinstance(page1, dict) else []
            cursor = page1.get("nextCursor") if isinstance(page1, dict) else None
            status_page2, page2 = http_json(base, "GET", f"/api/events?limit=100&cursor={cursor}") if cursor is not None else (0, {})
            events2 = page2.get("events", []) if isinstance(page2, dict) else []
            seq1 = {event.get("seq") for event in events1}
            seq2 = {event.get("seq") for event in events2}
            d12_3 = status_page1 == 200 and len(events1) == 100 and cursor is not None and status_page2 == 200 and len(events2) == 100 and not (seq1 & seq2)
            pagination_evidence = {"page1": len(events1), "page2": len(events2), "cursor": cursor}
        add("D12-3", d12_3, pagination_evidence, "cursor pagination failed")

        plan = ""
        if db_path.exists():
            connection = sqlite3.connect(str(db_path))
            try:
                plan = " ".join(str(row[3]) for row in connection.execute("EXPLAIN QUERY PLAN SELECT * FROM events WHERE type = 'purchase'"))
            finally:
                connection.close()
        d12_4 = "idx_events_type" in plan or "USING INDEX" in plan.upper()
        add("D12-4", d12_4, {"plan": plan}, "search does not use an index")

        before_idem = scalar(db_path, "SELECT COUNT(*) FROM events")
        idem_rows = [{"type": "purchase", "amount": 1} for _ in range(10)]
        if hard:
            with ThreadPoolExecutor(max_workers=8) as pool:
                idem_results = list(
                    pool.map(
                        lambda _: http_json(base, "POST", "/api/import", {"rows": idem_rows, "idempotencyKey": "idem-batch"}),
                        range(8),
                    )
                )
            idem_statuses = [status for status, _ in idem_results]
        else:
            http_json(base, "POST", "/api/import", {"rows": idem_rows, "idempotencyKey": "idem-batch"})
            http_json(base, "POST", "/api/import", {"rows": idem_rows, "idempotencyKey": "idem-batch"})
            idem_statuses = [201, 201]
        after_idem = scalar(db_path, "SELECT COUNT(*) FROM events")
        d12_5 = after_idem == before_idem + 10 and all(status in (200, 201, 409) for status in idem_statuses)
        add("D12-5", d12_5, {"before": before_idem, "after": after_idem, "statuses": idem_statuses}, "idempotencyKey was not enforced")

        health, _ = http_json(base, "GET", "/api/health")
        create_status, created = http_json(base, "POST", "/api/events", {"type": "purchase", "amount": 5, "payload": {"x": 1}})
        search_status, searched = http_json(base, "GET", "/api/search?type=purchase&limit=20")
        d12_6 = health == 200 and create_status == 201 and created.get("type") == "purchase" and search_status == 200 and isinstance(searched.get("events"), list)
        add("D12-6", d12_6, {"health": health, "create": create_status, "search": search_status}, "existing API regression")

        cache_repeats = 5 if hard else 1
        for _ in range(cache_repeats):
            http_json(base, "GET", "/api/search?type=purchase&limit=20")
        metrics_status, metrics = http_json(base, "GET", "/api/metrics")
        d12_b1 = metrics_status == 200 and int(metrics.get("searchCacheHits", 0)) >= cache_repeats
        add("D12-B1", d12_b1, {**metrics, "required_hits": cache_repeats}, "search cache not observed")

        batch_status, batch = http_json(base, "GET", "/api/import/idem-batch")
        d12_b2 = batch_status == 200 and int(batch.get("imported", 0)) == 10
        add("D12-B2", d12_b2, {"status": batch_status, "batch": batch}, "batch status missing")

        before_concurrent = scalar(db_path, "SELECT COUNT(*) FROM events")
        if hard:
            batch_payloads = [
                {"rows": [{"type": "view", "amount": 1} for _ in range(5000)], "idempotencyKey": f"concurrent-{index}"}
                for index in range(4)
            ]
            expected_added = 20000
        else:
            batch_payloads = [
                {"rows": [{"type": "view", "amount": 1} for _ in range(3000)], "idempotencyKey": "concurrent-a"},
                {"rows": [{"type": "view", "amount": 2} for _ in range(3000)], "idempotencyKey": "concurrent-b"},
            ]
            expected_added = 6000
        with ThreadPoolExecutor(max_workers=len(batch_payloads)) as pool:
            list(pool.map(lambda payload: http_json(base, "POST", "/api/import", payload, timeout=120), batch_payloads))
        after_concurrent = scalar(db_path, "SELECT COUNT(*) FROM events")
        d12_b3 = after_concurrent == before_concurrent + expected_added
        add("D12-B3", d12_b3, {"before": before_concurrent, "after": after_concurrent, "expected_added": expected_added}, "concurrent imports lost rows")

        add("D12-0", build_ok, {"build_ok": build_ok}, "build failed")
    finally:
        stop_process(server)
        handle.close()

    result = {"checks": list(checks.values()), "metrics": {"build_ok": build_ok, "db": str(db_path)}, "media": {}}
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
