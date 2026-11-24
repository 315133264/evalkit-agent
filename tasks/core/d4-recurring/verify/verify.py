#!/usr/bin/env python3
"""D4 recurring-booking verifier."""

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


class Checker:
    def __init__(self) -> None:
        self.checks: dict[str, dict[str, Any]] = {}

    def set(self, check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        self.checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": notes}

    def as_list(self) -> list[dict[str, Any]]:
        return list(self.checks.values())


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 10.0) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"content-type": "application/json"})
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


def wait_server(base: str, timeout: float = 40.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if http_json(base, "GET", "/api/rooms", timeout=1.0)[0] == 200:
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


def db_count(db_path: Path) -> int | None:
    if not db_path.exists():
        return None
    try:
        connection = sqlite3.connect(str(db_path))
        try:
            row = connection.execute("SELECT COUNT(*) FROM bookings").fetchone()
            return int(row[0]) if row else 0
        finally:
            connection.close()
    except sqlite3.Error:
        return None


def extract_bookings(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, dict):
        if isinstance(body.get("bookings"), list):
            return [item for item in body["bookings"] if isinstance(item, dict)]
        if body.get("id"):
            return [body]
    if isinstance(body, list):
        return [item for item in body if isinstance(item, dict)]
    return []


def get_date(base: str, date: str) -> list[dict[str, Any]]:
    status, body = http_json(base, "GET", f"/api/bookings?date={date}")
    return body if status == 200 and isinstance(body, list) else []


def create(base: str, payload: dict[str, Any]) -> tuple[int, Any]:
    return http_json(base, "POST", "/api/bookings", payload)


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");
(async () => {
  const result = { ok: false, repeat_options: 0, page_errors: [], error: null };
  const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"], executablePath: process.env.CHROME_PATH || undefined });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on("pageerror", (error) => result.page_errors.push(String(error)));
    await page.goto(process.env.BASE_URL, { waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("booking-form").waitFor({ timeout: 8000 });
    result.repeat_options = await page.getByTestId("repeat-select").locator("option").count();
    result.ok = true;
  } catch (error) {
    result.error = String(error);
  } finally {
    await browser.close().catch(() => {});
    fs.writeFileSync(process.env.UI_RESULT_PATH, JSON.stringify(result, null, 2));
  }
})();
"""


def run_ui(workspace: Path, base: str, output_dir: Path) -> dict[str, Any]:
    result_path = output_dir / "ui-result.json"
    script = output_dir / "ui-check.cjs"
    script.write_text(UI_SCRIPT, encoding="utf-8")
    env = os.environ.copy()
    env.update({"BASE_URL": base, "UI_RESULT_PATH": str(result_path), "NODE_PATH": str(workspace / "node_modules")})
    if Path("/usr/bin/google-chrome").is_file():
        env["CHROME_PATH"] = "/usr/bin/google-chrome"
    try:
        subprocess.run(["node", str(script)], cwd=str(workspace), env=env, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "ui timeout", "page_errors": []}
    if not result_path.is_file():
        return {"ok": False, "error": "ui result missing", "page_errors": []}
    return json.loads(result_path.read_text(encoding="utf-8"))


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

    checker = Checker()
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    db_path = output_dir / "d4-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d4-build.log"
    try:
        build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
        build_log.write_text(f"[stdout]\n{build.stdout}\n[stderr]\n{build.stderr}\n", encoding="utf-8")
        build_ok = build.returncode == 0
    except Exception as exc:  # noqa: BLE001
        build_log.write_text(f"build failed: {exc}\n", encoding="utf-8")
        build_ok = False

    server_log = logs_dir / "d4-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D4-{index}" for index in range(0, 10)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {"checks": checker.as_list(), "metrics": {"build_ok": build_ok, "server_ok": False}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    # Seed two single bookings for 白榆 on 11-23 and 11-30.
    for date in ("2026-11-23", "2026-11-30"):
        create(
            base,
            {"title": "初始白榆", "roomId": "R2", "date": date, "startTime": "10:00", "endTime": "11:00", "attendees": 3, "repeatCount": 1},
        )
    initial_count = db_count(db_path)

    # D4-1: repeat 3 on 青竹.
    status_3, body_3 = create(
        base,
        {"title": "青竹周会", "roomId": "R1", "date": "2026-11-16", "startTime": "10:00", "endTime": "11:00", "attendees": 3, "repeatCount": 3},
    )
    bookings_3 = extract_bookings(body_3)
    dates_3 = sorted(item.get("date") for item in bookings_3)
    ids_3 = {item.get("id") for item in bookings_3}
    fields_3 = all(
        item.get("roomId") == "R1" and item.get("startTime") == "10:00" and item.get("endTime") == "11:00" and item.get("attendees") == 3
        for item in bookings_3
    )
    d4_1 = status_3 == 201 and len(bookings_3) == 3 and dates_3 == ["2026-11-16", "2026-11-23", "2026-11-30"] and len(ids_3) == 3 and fields_3
    checker.set("D4-1", d4_1, {"status": status_3, "dates": dates_3, "ids": len(ids_3)}, "" if d4_1 else "repeat 3 dates/count wrong")

    # D4-2: repeat 2 and 4, including cross-month.
    _, body_2 = create(
        base,
        {"title": "两次", "roomId": "R1", "date": "2026-11-16", "startTime": "12:00", "endTime": "13:00", "attendees": 2, "repeatCount": 2},
    )
    bookings_2 = extract_bookings(body_2)
    _, body_4 = create(
        base,
        {"title": "四次", "roomId": "R1", "date": "2026-11-16", "startTime": "13:00", "endTime": "14:00", "attendees": 2, "repeatCount": 4},
    )
    bookings_4 = extract_bookings(body_4)
    dates_4 = sorted(item.get("date") for item in bookings_4)
    d4_2 = (
        len(bookings_2) == 2
        and len(bookings_4) == 4
        and dates_4 == ["2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07"]
    )
    checker.set("D4-2", d4_2, {"two": len(bookings_2), "four": len(bookings_4), "dates4": dates_4}, "" if d4_2 else "repeat 2/4 or cross-month wrong")

    # D4-3: persisted rows and unique IDs.
    db_ids = db_count(db_path)
    d4_3 = db_ids is not None and db_ids >= 2 + 3 + 2 + 4 and len(ids_3) == 3
    checker.set("D4-3", d4_3, {"db_count": db_ids}, "" if d4_3 else "rows missing")

    # D4-4: conflict batch on 白榆 repeat 4.
    before_conflict = db_count(db_path)
    conflict_status, conflict_body = create(
        base,
        {"title": "白榆冲突", "roomId": "R2", "date": "2026-11-16", "startTime": "10:00", "endTime": "11:00", "attendees": 3, "repeatCount": 4},
    )
    conflicts = conflict_body.get("conflicts", []) if isinstance(conflict_body, dict) else []
    d4_4 = conflict_status == 409 and "2026-11-23" in conflicts and "2026-11-30" in conflicts
    checker.set("D4-4", d4_4, {"status": conflict_status, "conflicts": conflicts}, "" if d4_4 else "batch conflict did not list all dates")

    # D4-5: no partial writes.
    after_conflict = db_count(db_path)
    no_16 = not any(item.get("roomId") == "R2" and item.get("startTime") == "10:00" for item in get_date(base, "2026-11-16"))
    no_07 = not any(item.get("roomId") == "R2" and item.get("startTime") == "10:00" for item in get_date(base, "2026-12-07"))
    d4_5 = before_conflict == after_conflict and no_16 and no_07
    checker.set("D4-5", d4_5, {"before": before_conflict, "after": after_conflict, "no_16": no_16, "no_07": no_07}, "" if d4_5 else "partial writes remained")

    # D4-6: adjacent batch allowed.
    adjacent_status, adjacent_body = create(
        base,
        {"title": "白榆相邻", "roomId": "R2", "date": "2026-11-16", "startTime": "11:00", "endTime": "12:00", "attendees": 3, "repeatCount": 4},
    )
    adjacent_bookings = extract_bookings(adjacent_body)
    d4_6 = adjacent_status == 201 and len(adjacent_bookings) == 4
    checker.set("D4-6", d4_6, {"status": adjacent_status, "count": len(adjacent_bookings)}, "" if d4_6 else "adjacent batch failed")

    # D4-7: server-side atomicity (same conflict, direct API).
    d4_7 = conflict_status == 409 and before_conflict == after_conflict
    checker.set("D4-7", d4_7, {"status": conflict_status, "before": before_conflict, "after": after_conflict}, "" if d4_7 else "server-side atomicity failed")

    # D4-8: single mode.
    single_status, single_body = create(
        base,
        {"title": "单次", "roomId": "R1", "date": "2026-11-17", "startTime": "09:00", "endTime": "10:00", "attendees": 2, "repeatCount": 1},
    )
    single_bookings = extract_bookings(single_body)
    d4_8 = single_status == 201 and len(single_bookings) == 1
    checker.set("D4-8", d4_8, {"status": single_status, "count": len(single_bookings)}, "" if d4_8 else "single mode failed")

    # D4-9: UI repeat selector.
    ui = run_ui(workspace, base, output_dir)
    d4_9 = bool(ui.get("ok")) and int(ui.get("repeat_options", 0)) >= 4
    checker.set("D4-9", d4_9, {"ui": ui}, "" if d4_9 else "repeat-select missing or incomplete")

    page_errors = ui.get("page_errors") or []
    checker.set(
        "D4-0",
        build_ok and server_ok and not page_errors,
        {"build_ok": build_ok, "server_ok": server_ok, "page_errors": page_errors},
        "" if build_ok and server_ok and not page_errors else "build/start/page error",
    )

    stop_process(server)
    result = {
        "checks": checker.as_list(),
        "metrics": {"build_ok": build_ok, "server_ok": server_ok, "db_count": db_count(db_path), "ui_error": ui.get("error")},
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
