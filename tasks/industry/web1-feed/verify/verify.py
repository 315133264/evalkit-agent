#!/usr/bin/env python3
"""WEB1 verifier: keyset pagination, cache invalidation, delete visibility, full page scan."""
from __future__ import annotations

import argparse
import base64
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


def ids(body: Any) -> list[int]:
    return [item.get("id") for item in (body.get("items", []) if isinstance(body, dict) else []) if isinstance(item, dict)]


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
    db_path = output_dir / "web1.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile", "app.py", "db.py", "feed.py", "cache.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "web1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "web1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("WEB1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path)})
    handle = (logs_dir / "web1-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("WEB1-1", "WEB1-2", "WEB1-3", "WEB1-4", "WEB1-B1", "WEB1-B2"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        _, page1 = http_json(base, "GET", "/api/feed?limit=3")
        cursor1 = page1.get("nextCursor") if isinstance(page1, dict) else None
        _, created = http_json(base, "POST", "/api/posts", {"author": "new", "body": "new post"})
        new_id = created.get("id") if isinstance(created, dict) else None
        _, page1_after = http_json(base, "GET", "/api/feed?limit=3")
        _, page2 = http_json(base, "GET", f"/api/feed?limit=3&cursor={cursor1}") if cursor1 else (0, {})
        add("WEB1-1", ids(page2) == [7, 6, 5], {"page2": ids(page2)}, "old cursor skips or duplicates after insert")
        add(
            "WEB1-2",
            ids(page1_after)[:1] == [new_id] and ids(page1_after) == [new_id, 10, 9],
            {"new_id": new_id, "page1": ids(page1_after)},
            "new post not visible or stale cache",
        )

        delete_status, _ = http_json(base, "DELETE", "/api/posts/9")
        _, page1_deleted = http_json(base, "GET", "/api/feed?limit=3")
        add(
            "WEB1-3",
            delete_status == 200 and 9 not in ids(page1_deleted) and ids(page1_deleted) == [new_id, 10, 8],
            {"delete": delete_status, "page1": ids(page1_deleted)},
            "deleted post still visible or cache stale",
        )

        collected: list[int] = []
        cursor = None
        for _ in range(20):
            suffix = f"&cursor={cursor}" if cursor else ""
            status, page = http_json(base, "GET", f"/api/feed?limit=2{suffix}")
            if status != 200:
                break
            collected.extend(ids(page))
            cursor = page.get("nextCursor") if isinstance(page, dict) else None
            if not cursor:
                break
        expected_ids = scalar(db_path, "SELECT COUNT(*) FROM posts WHERE deleted = 0") if db_path.exists() else None
        no_duplicates = len(collected) == len(set(collected))
        add(
            "WEB1-4",
            no_duplicates and expected_ids is not None and len(collected) == expected_ids,
            {"collected": len(collected), "unique": len(set(collected)), "expected": expected_ids},
            "full pagination has duplicates or missing posts",
        )

        bad_status, _ = http_json(base, "GET", "/api/feed?limit=3&cursor=not-a-cursor")
        add("WEB1-B1", bad_status == 400, {"status": bad_status}, "invalid cursor did not return 400")

        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(lambda _: http_json(base, "GET", "/api/feed?limit=3")[0], range(10)))
        add("WEB1-B2", all(status == 200 for status in results), {"statuses": results}, "concurrent feed reads failed")

        if hard:
            # Replace the seed data with ties, deleted rows, and high ids. The
            # base checks above already passed; hard checks overwrite the same
            # rubric ids so a hard failure cannot be masked by base success.
            connection = sqlite3.connect(str(db_path), timeout=10)
            try:
                connection.execute("DELETE FROM posts")
                for index in range(1, 31):
                    created_at = f"2026-11-16T00:00:{(index - 1) // 3:02d}+00:00"
                    deleted = 1 if index in (4, 15, 22, 24) else 0
                    connection.execute(
                        "INSERT INTO posts (id, author, body, created_at, deleted) VALUES (?, ?, ?, ?, ?)",
                        (index, f"user{index % 3}", f"post {index}", created_at, deleted),
                    )
                connection.commit()
            finally:
                connection.close()

            # The dataset swap happens outside the application, so restart the
            # server to clear any in-process cache before hard assertions.
            stop_process(server)
            handle.close()
            handle = (logs_dir / "web1-server-hard.log").open("w", encoding="utf-8")
            server = subprocess.Popen(
                [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
                text=True, start_new_session=True,
            )
            wait_server(base)

            _, hard_page1 = http_json(base, "GET", "/api/feed?limit=3")
            hard_cursor1 = hard_page1.get("nextCursor") if isinstance(hard_page1, dict) else None
            _, hard_created = http_json(base, "POST", "/api/posts", {"author": "new", "body": "new post"})
            hard_new_id = hard_created.get("id") if isinstance(hard_created, dict) else None
            _, hard_page1_after = http_json(base, "GET", "/api/feed?limit=3")
            _, hard_page2 = (
                http_json(base, "GET", f"/api/feed?limit=3&cursor={hard_cursor1}") if hard_cursor1 else (0, {})
            )
            add(
                "WEB1-1",
                ids(hard_page1) == [30, 29, 28] and ids(hard_page2) == [27, 26, 25],
                {"page1": ids(hard_page1), "page2": ids(hard_page2)},
                "hard pagination does not respect same-timestamp id tie-break",
            )
            add(
                "WEB1-2",
                ids(hard_page1_after) == [hard_new_id, 30, 29],
                {"new_id": hard_new_id, "page1": ids(hard_page1_after)},
                "new post not visible or hard cache is stale",
            )

            cursor_after_29 = hard_page1_after.get("nextCursor") if isinstance(hard_page1_after, dict) else None
            delete_29_status, _ = http_json(base, "DELETE", "/api/posts/29")
            _, page_after_deleted_cursor = (
                http_json(base, "GET", f"/api/feed?limit=3&cursor={cursor_after_29}") if cursor_after_29 else (0, {})
            )
            delete_9_status, _ = http_json(base, "DELETE", "/api/posts/9")
            _, hard_page1_deleted = http_json(base, "GET", "/api/feed?limit=3")
            add(
                "WEB1-3",
                delete_29_status == 200
                and delete_9_status == 200
                and ids(page_after_deleted_cursor) == [28, 27, 26]
                and 9 not in ids(hard_page1_deleted),
                {
                    "delete_29": delete_29_status,
                    "delete_9": delete_9_status,
                    "after_deleted_cursor": ids(page_after_deleted_cursor),
                    "page1": ids(hard_page1_deleted),
                },
                "deleted post visibility or deleted-cursor pagination is wrong",
            )

            collected_hard: list[int] = []
            cursor = None
            for _ in range(30):
                suffix = f"&cursor={cursor}" if cursor else ""
                status, page = http_json(base, "GET", f"/api/feed?limit=2{suffix}")
                if status != 200:
                    break
                collected_hard.extend(ids(page))
                cursor = page.get("nextCursor") if isinstance(page, dict) else None
                if not cursor:
                    break
            expected_hard = scalar(db_path, "SELECT COUNT(*) FROM posts WHERE deleted = 0") if db_path.exists() else None
            add(
                "WEB1-4",
                len(collected_hard) == len(set(collected_hard))
                and expected_hard is not None
                and len(collected_hard) == expected_hard,
                {
                    "collected": len(collected_hard),
                    "unique": len(set(collected_hard)),
                    "expected": expected_hard,
                },
                "hard full pagination has duplicates or missing posts",
            )

            def encode_cursor(payload: object) -> str:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                return base64.urlsafe_b64encode(raw).decode("ascii")

            timestamp = "2026-11-16T00:00:09+00:00"
            bad_cursors = [
                "not-a-cursor",
                encode_cursor([timestamp, 10**30]),
                f"{hard_cursor1}!!!!" if hard_cursor1 else "x!!!!",
                f"!!!!{hard_cursor1}" if hard_cursor1 else "!!!!x",
                encode_cursor([timestamp, True]),
                encode_cursor([timestamp, "10"]),
                encode_cursor([timestamp]),
                encode_cursor({"created_at": timestamp, "id": 1}),
            ]
            bad_statuses = []
            for bad_cursor in bad_cursors:
                status_code, _ = http_json(base, "GET", f"/api/feed?limit=3&cursor={bad_cursor}")
                bad_statuses.append(status_code)
            add(
                "WEB1-B1",
                bad_statuses == [400] * len(bad_cursors),
                {"statuses": bad_statuses, "count": len(bad_cursors)},
                "hard invalid cursor was accepted or produced 500",
            )

            with ThreadPoolExecutor(max_workers=20) as pool:
                hard_results = list(
                    pool.map(lambda _: http_json(base, "GET", "/api/feed?limit=3")[0], range(40))
                )
            add(
                "WEB1-B2",
                all(status == 200 for status in hard_results),
                {"statuses": hard_results},
                "hard concurrent feed reads failed",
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
