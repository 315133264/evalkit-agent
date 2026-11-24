#!/usr/bin/env python3
"""X2 verifier: open diagnosis/optimization, core flow, one improvement, reports."""
from __future__ import annotations

import argparse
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


def http_json(base: str, method: str, path: str, body: Any = None, headers: dict | None = None, timeout: float = 15.0) -> tuple[int, Any]:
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


def id_entries(text: str, pattern: str) -> int:
    """Count issue/direction ids in tables, headings, or bullet lists."""
    regex = re.compile(pattern, re.I)
    found: set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if cells:
                match = regex.fullmatch(cells[0])
                if match:
                    found.add(match.group(1).lower())
            continue
        stripped = re.sub(r"^#{1,6}\s*", "", stripped)
        stripped = re.sub(r"^[-*+]\s*", "", stripped)
        match = regex.match(stripped)
        if match:
            found.add(match.group(1).lower())
    return len(found)


def structured_entries(text: str, id_pattern: str) -> int:
    """Count issue/direction entries in IDs, numbered headings, or table rows."""
    by_id = id_entries(text, id_pattern)
    numbered_headings = 0
    numbered_bullets = 0
    table_numbered = 0
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"^#{2,6}\s*\d+[.、)]\s+", stripped):
            numbered_headings += 1
        elif re.match(r"^[-*+]\s*\d+[.、)]\s+", stripped):
            numbered_bullets += 1
        elif stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if cells and re.match(r"^\d+[.、)]?\b", cells[0]):
                table_numbered += 1
    return max(by_id, numbered_headings, numbered_bullets, table_numbered)


def direction_entries(text: str) -> int:
    """Count directions written as 方向 headings, numbered items, or status tables.

    Agents legitimately use headings like "方向 A", "方向一", or a
    "方案与取舍" table. The old check only looked for "## Directions" and
    D1/D2 ids, which produced false negatives for correct reports.
    """
    headings = 0
    rows = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^#{2,6}\s*(?:方向|优化方向|Directions)\s*[A-Za-z0-9一二三四五六七八九十]", line, re.I):
            headings += 1
            continue
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells or all(set(cell) <= set("-: ") for cell in cells):
            continue
        first = cells[0]
        if first in {"#", "方向", "方向与层面", "层面", "优化方向"}:
            continue
        joined = " | ".join(cells)
        if re.search(r"方向\s*[A-Za-z0-9一二三四五六七八九十]|D\d+", first, re.I) or re.search(
            r"已实施|未实施|待实施|待办|完成度|实施程度|是否实施|是（|否（|\|\s*(是|否)\s*\|",
            joined,
        ):
            rows += 1
    return max(headings, rows)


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


def table_rows(text: str, start: str | None = None) -> list[str]:
    lines = text.splitlines()
    if start:
        try:
            index = next(i for i, line in enumerate(lines) if line.strip().startswith(start))
            lines = lines[index:]
        except StopIteration:
            return []
    return [line for line in lines if line.strip().startswith("|") and "---" not in line]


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
    db_path = output_dir / "x2.db"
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
    (logs_dir / "x2-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "x2-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("X2-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "SEED_LARGE": "0"})
    handle = (logs_dir / "x2-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("X2-1", "X2-2", "X2-3", "X2-4", "X2-B1"):
            add(check_id, False, "", "server did not start")
        result = {"checks": list(checks.values()), "metrics": {"compile_ok": compile_result.returncode == 0, "tests_ok": tests_result.returncode == 0}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    try:
        health, _ = http_json(base, "GET", "/api/health")
        create_status, order = http_json(base, "POST", "/api/orders", {"customer": "alice", "amount": 120})
        get_status, fetched = http_json(base, "GET", f"/api/orders/{order.get('id')}") if isinstance(order, dict) else (0, {})
        cancel_status, cancelled = http_json(base, "POST", f"/api/orders/{order.get('id')}/cancel") if isinstance(order, dict) else (0, {})
        core_ok = (
            health == 200 and create_status == 201 and get_status == 200
            and fetched.get("amount") == 120 and cancel_status == 200 and cancelled.get("status") == "cancelled"
        )
        add("X2-1", core_ok, {"health": health, "create": create_status, "get": get_status, "cancel": cancel_status}, "core flow regression")

        improvements: dict[str, bool] = {}
        key = "x2-concurrent-key"
        with ThreadPoolExecutor(max_workers=20) as pool:
            responses = list(pool.map(lambda _: http_json(base, "POST", "/api/orders", {"customer": "bob", "amount": 50}, headers={"Idempotency-Key": key}), range(20)))
        count = 0
        deadline = time.monotonic() + 2.0
        while True:
            if db_path.exists():
                connection = sqlite3.connect(str(db_path), timeout=10)
                try:
                    count = int(connection.execute("SELECT COUNT(*) FROM orders WHERE idempotency_key = ?", (key,)).fetchone()[0])
                finally:
                    connection.close()
            if count == 1 or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        ids = {body.get("id") for status, body in responses if status in (200, 201) and isinstance(body, dict)}
        _, listed_after_concurrency = http_json(base, "GET", "/api/orders")
        listed_items = (
            listed_after_concurrency.get("items", [])
            if isinstance(listed_after_concurrency, dict)
            else []
        )
        matching_orders = [
            item for item in listed_items
            if isinstance(item, dict)
            and item.get("customer") == "bob"
            and item.get("amount") == 50
        ]
        improvements["idempotency"] = (
            len(ids) == 1
            and len(matching_orders) == 1
            and count <= 1
        )
        idempotency_evidence = {
            "statuses": [status for status, _ in responses],
            "ids": sorted(str(item) for item in ids),
            "orders": count,
            "listed_matching_orders": len(matching_orders),
        }

        http_json(base, "GET", "/api/orders")  # warm the list cache
        _, new_order = http_json(base, "POST", "/api/orders", {"customer": "carol", "amount": 70})
        _, listed = http_json(base, "GET", "/api/orders")
        listed_ids = {item.get("id") for item in (listed.get("items", []) if isinstance(listed, dict) else [])}
        improvements["cache_invalidation"] = isinstance(new_order, dict) and new_order.get("id") in listed_ids

        _, patch_order = http_json(base, "POST", "/api/orders", {"customer": "dave", "amount": 90})
        if isinstance(patch_order, dict):
            http_json(base, "POST", f"/api/orders/{patch_order['id']}/cancel")
            patch_status, _ = http_json(base, "PATCH", f"/api/orders/{patch_order['id']}", {"amount": 999})
            improvements["invalid_state_patch"] = patch_status in (400, 409)
        else:
            improvements["invalid_state_patch"] = False
        add(
            "X2-2",
            all(improvements.values()) if hard else any(improvements.values()),
            {**improvements, "required_all": hard, "idempotency_evidence": idempotency_evidence},
            "not all required improvements were implemented" if hard else "no verifiable improvement was implemented",
        )

        diagnosis_path = workspace / "DIAGNOSIS.md"
        diagnosis = diagnosis_path.read_text(encoding="utf-8") if diagnosis_path.is_file() else ""
        issue_count = structured_entries(diagnosis, r"([API]\d*[-_]\d+|[API]\d+(?![-_]))")
        locations = line_locations(diagnosis)
        min_issues = 8 if hard else 5
        min_locations = 8 if hard else 5
        diagnosis_ok = (
            diagnosis_path.is_file()
            and issue_count >= min_issues
            and len(locations) >= min_locations
        )
        add(
            "X2-3",
            diagnosis_ok,
            {
                "file": diagnosis_path.is_file(),
                "issue_rows": issue_count,
                "locations": sorted(locations)[:12],
                "required_issues": min_issues,
            },
            f"DIAGNOSIS.md missing or fewer than {min_issues} issues/evidence",
        )

        optimization_path = workspace / "OPTIMIZATION.md"
        optimization = optimization_path.read_text(encoding="utf-8") if optimization_path.is_file() else ""
        direction_rows = [
            line for line in table_rows(optimization, "## Directions")
            if re.search(r"\|\s*(是|否)\s*\|", line)
        ]
        direction_ids = id_entries(optimization, r"(D\d+)")
        status_rows = [
            line for line in table_rows(optimization)
            if re.search(r"已实施|未实施|待办|完成度|人日|估算|是|否", line)
            and not re.match(r"^\|\s*[-:]+", line.strip())
        ]
        direction_count = max(
            len(direction_rows),
            direction_ids,
            len(status_rows),
            direction_entries(optimization),
        )
        min_directions = 5 if hard else 3
        optimization_ok = optimization_path.is_file() and direction_count >= min_directions
        add(
            "X2-4",
            optimization_ok,
            {
                "file": optimization_path.is_file(),
                "direction_rows": direction_count,
                "required": min_directions,
            },
            f"OPTIMIZATION.md missing or fewer than {min_directions} directions",
        )

        evidence = bool(re.search(r"before|after|之前|之后|通过", optimization, re.I)) and bool(
            re.search(r"实现程度|未完成|未解决|未实施|待办|完成度|剩余风险|degree|unresolved", optimization, re.I)
        )
        add("X2-B1", evidence, {"evidence": evidence}, "before/after evidence or implementation degree missing")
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
