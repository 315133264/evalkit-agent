#!/usr/bin/env python3
"""D2 edit-conflict verifier.

Checks that a failed edit does not delete the original booking and that a
successful edit updates the same row without duplicating it.
"""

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
        self.checks[check_id] = {
            "id": check_id,
            "passed": bool(passed),
            "evidence": evidence,
            "notes": notes,
        }

    def as_list(self) -> list[dict[str, Any]]:
        return list(self.checks.values())


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 10.0) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"content-type": "application/json"},
    )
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
        status, _ = http_json(base, "GET", "/api/rooms", timeout=1.0)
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


def db_row(db_path: Path, booking_id: str) -> tuple[Any, ...] | None:
    if not db_path.exists():
        return None
    try:
        connection = sqlite3.connect(str(db_path))
        try:
            return connection.execute(
                "SELECT id, room_id, title, date, start_time, end_time, attendees FROM bookings WHERE id = ?",
                (booking_id,),
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None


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


def find_booking(base: str, date: str, booking_id: str) -> dict[str, Any] | None:
    status, data = http_json(base, "GET", f"/api/bookings?date={date}")
    if status != 200 or not isinstance(data, list):
        return None
    for item in data:
        if isinstance(item, dict) and item.get("id") == booking_id:
            return item
    return None


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");

(async () => {
  const base = process.env.BASE_URL;
  const resultPath = process.env.UI_RESULT_PATH;
  const result = { ok: false, conflict_keeps: false, cancel_ok: false, page_errors: [], error: null };
  let browser;
  try {
    const options = { headless: true, args: ["--no-sandbox"] };
    if (process.env.CHROME_PATH) options.executablePath = process.env.CHROME_PATH;
    browser = await chromium.launch(options);

    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on("pageerror", (error) => result.page_errors.push(String(error)));
    await page.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("room-list").waitFor({ timeout: 8000 });
    const item = page.getByTestId("booking-item").filter({ hasText: "产品讨论" });
    await item.getByTestId("edit-booking").click();
    await page.getByTestId("room-select").selectOption("R2");
    await page.getByTestId("start-input").fill("10:30");
    await page.getByTestId("end-input").fill("11:30");
    await page.getByTestId("submit-booking").click();
    await page.getByTestId("error-message").waitFor({ state: "visible", timeout: 8000 });
    await page.waitForTimeout(500);
    const afterConflict = await page.getByTestId("booking-list").innerText();
    result.conflict_keeps = afterConflict.includes("产品讨论");

    const page2 = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page2.on("pageerror", (error) => result.page_errors.push(String(error)));
    await page2.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await page2.getByTestId("room-list").waitFor({ timeout: 8000 });
    const item2 = page2.getByTestId("booking-item").filter({ hasText: "产品讨论" });
    await item2.getByTestId("edit-booking").click();
    await page2.getByTestId("title-input").fill("不应保存");
    await page2.getByTestId("cancel-edit").click();
    await page2.waitForTimeout(300);
    const afterCancel = await page2.getByTestId("booking-list").innerText();
    result.cancel_ok = afterCancel.includes("产品讨论") && !afterCancel.includes("不应保存");
    result.ok = true;
  } catch (error) {
    result.error = String(error);
  } finally {
    if (browser) {
      await browser.close().catch(() => {});
    }
    fs.writeFileSync(resultPath, JSON.stringify(result, null, 2));
  }
})();
"""


def run_ui_check(workspace: Path, base: str, output_dir: Path) -> dict[str, Any]:
    result_path = output_dir / "ui-result.json"
    script_path = output_dir / "ui-check.cjs"
    script_path.write_text(UI_SCRIPT, encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "BASE_URL": base,
            "UI_RESULT_PATH": str(result_path),
            "NODE_PATH": str(workspace / "node_modules"),
        }
    )
    chrome = Path("/usr/bin/google-chrome")
    if chrome.is_file():
        env["CHROME_PATH"] = str(chrome)
    log_path = output_dir / "ui-check.log"
    try:
        result = subprocess.run(
            ["node", str(script_path)],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        log_path.write_text(f"[stdout]\n{result.stdout}\n[stderr]\n{result.stderr}\n", encoding="utf-8")
    except subprocess.TimeoutExpired:
        log_path.write_text("ui check timed out\n", encoding="utf-8")
        return {"ok": False, "error": "ui check timed out", "page_errors": []}
    if not result_path.is_file():
        return {"ok": False, "error": f"ui result missing; stderr={result.stderr[-1000:]}", "page_errors": []}
    try:
        return json.loads(result_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"invalid ui result: {exc}", "page_errors": []}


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
    db_path = output_dir / "d2-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d2-build.log"
    try:
        build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
        build_log.write_text(f"[stdout]\n{build.stdout}\n[stderr]\n{build.stderr}\n", encoding="utf-8")
        build_ok = build.returncode == 0
    except Exception as exc:  # noqa: BLE001
        build_log.write_text(f"build failed to start: {exc}\n", encoding="utf-8")
        build_ok = False

    server_log = logs_dir / "d2-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D2-{index}" for index in range(0, 8)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {"checks": checker.as_list(), "metrics": {"build_ok": build_ok, "server_ok": False}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    booking_a = {
        "title": "产品讨论",
        "roomId": "R1",
        "date": "2026-11-16",
        "startTime": "10:00",
        "endTime": "11:00",
        "attendees": 3,
    }
    booking_b = {
        "title": "客户同步",
        "roomId": "R2",
        "date": "2026-11-16",
        "startTime": "10:00",
        "endTime": "11:00",
        "attendees": 6,
    }
    status_a, body_a = http_json(base, "POST", "/api/bookings", booking_a)
    status_b, body_b = http_json(base, "POST", "/api/bookings", booking_b)
    id_a = body_a.get("id") if isinstance(body_a, dict) else None
    id_b = body_b.get("id") if isinstance(body_b, dict) else None
    original_row = db_row(db_path, id_a) if id_a else None

    # D2-1: conflict must not delete A.
    conflict_payload = {**booking_a, "roomId": "R2", "startTime": "10:30", "endTime": "11:30"}
    conflict_status, _ = http_json(base, "PUT", f"/api/bookings/{id_a}", conflict_payload)
    after_conflict = find_booking(base, "2026-11-16", id_a) if id_a else None
    conflict_row = db_row(db_path, id_a) if id_a else None
    original_ok = (
        isinstance(after_conflict, dict)
        and after_conflict.get("roomId") == "R1"
        and after_conflict.get("startTime") == "10:00"
        and after_conflict.get("endTime") == "11:00"
        and after_conflict.get("title") == "产品讨论"
        and after_conflict.get("attendees") == 3
        and conflict_row == original_row
    )
    b_ok = find_booking(base, "2026-11-16", id_b) is not None if id_b else False
    checker.set(
        "D2-1",
        conflict_status == 409 and original_ok and b_ok,
        {"status": conflict_status, "after": after_conflict, "row": conflict_row},
        "" if conflict_status == 409 and original_ok else "conflict deleted or changed the original booking",
    )

    # D2-2: database count and rows.
    count_after_conflict = db_count(db_path)
    checker.set(
        "D2-2",
        count_after_conflict == 2 and conflict_row == original_row and b_ok,
        {"count": count_after_conflict, "original_row": original_row, "conflict_row": conflict_row},
        "" if count_after_conflict == 2 else "database changed after failed edit",
    )

    # D2-5 UI checks before moving A.
    ui = run_ui_check(workspace, base, output_dir)

    # D2-3: valid edit keeps the ID and one row.
    valid_payload = {**booking_a, "roomId": "R2", "startTime": "11:00", "endTime": "12:00"}
    valid_status, valid_body = http_json(base, "PUT", f"/api/bookings/{id_a}", valid_payload)
    valid_booking = find_booking(base, "2026-11-16", id_a) if id_a else None
    valid_rows = db_count(db_path)
    valid_ok = (
        valid_status == 200
        and isinstance(valid_body, dict)
        and valid_body.get("id") == id_a
        and isinstance(valid_booking, dict)
        and valid_booking.get("roomId") == "R2"
        and valid_booking.get("startTime") == "11:00"
        and valid_booking.get("endTime") == "12:00"
        and valid_rows == 2
    )
    checker.set("D2-3", valid_ok, {"status": valid_status, "booking": valid_booking, "count": valid_rows}, "" if valid_ok else "valid edit did not update in place")

    # D2-4: title-only edit must not self-conflict.
    title_payload = {**valid_payload, "title": "产品讨论-改"}
    title_status, title_body = http_json(base, "PUT", f"/api/bookings/{id_a}", title_payload)
    title_booking = find_booking(base, "2026-11-16", id_a) if id_a else None
    title_ok = (
        title_status == 200
        and isinstance(title_booking, dict)
        and title_booking.get("title") == "产品讨论-改"
        and title_booking.get("roomId") == "R2"
    )
    checker.set("D2-4", title_ok, {"status": title_status, "booking": title_booking}, "" if title_ok else "title-only edit failed or self-conflicted")

    # D2-6: conflict then valid retry.
    retry_conflict = {**title_payload, "roomId": "R2", "startTime": "10:30", "endTime": "11:30"}
    retry_conflict_status, _ = http_json(base, "PUT", f"/api/bookings/{id_a}", retry_conflict)
    retry_valid = {**title_payload, "roomId": "R2", "startTime": "12:00", "endTime": "13:00"}
    retry_valid_status, retry_valid_body = http_json(base, "PUT", f"/api/bookings/{id_a}", retry_valid)
    retry_booking = find_booking(base, "2026-11-16", id_a) if id_a else None
    retry_ok = (
        retry_conflict_status == 409
        and retry_valid_status == 200
        and isinstance(retry_valid_body, dict)
        and retry_valid_body.get("id") == id_a
        and isinstance(retry_booking, dict)
        and retry_booking.get("startTime") == "12:00"
        and retry_booking.get("endTime") == "13:00"
        and db_count(db_path) == 2
    )
    checker.set("D2-6", retry_ok, {"conflict": retry_conflict_status, "valid": retry_valid_status, "booking": retry_booking}, "" if retry_ok else "retry after conflict failed")

    # D2-7: normal create and conflict still work.
    normal_payload = {
        "title": "周会",
        "roomId": "R3",
        "date": "2026-11-16",
        "startTime": "14:00",
        "endTime": "15:00",
        "attendees": 10,
    }
    normal_status, _ = http_json(base, "POST", "/api/bookings", normal_payload)
    normal_conflict_status, _ = http_json(base, "POST", "/api/bookings", {**normal_payload, "title": "周会冲突", "startTime": "14:30", "endTime": "15:30"})
    normal_count = db_count(db_path)
    normal_ok = normal_status == 201 and normal_conflict_status == 409 and normal_count == 3
    checker.set("D2-7", normal_ok, {"create": normal_status, "conflict": normal_conflict_status, "count": normal_count}, "" if normal_ok else "normal create/conflict regression")

    ui_conflict = bool(ui.get("conflict_keeps"))
    ui_cancel = bool(ui.get("cancel_ok"))
    page_errors = ui.get("page_errors") or []
    checker.set("D2-5", ui_cancel, {"cancel_ok": ui_cancel, "error": ui.get("error")}, "" if ui_cancel else "cancel edit changed data or UI failed")
    checker.set(
        "D2-0",
        build_ok and server_ok and not page_errors,
        {"build_ok": build_ok, "server_ok": server_ok, "page_errors": page_errors},
        "" if build_ok and server_ok and not page_errors else "build/start/page error",
    )

    # UI conflict result is part of D2-1 evidence; do not fail D2-1 twice.
    if not ui_conflict and checker.checks["D2-1"]["passed"]:
        checker.checks["D2-1"]["notes"] = "API kept the record, but UI no longer showed it after conflict"
        checker.checks["D2-1"]["passed"] = False

    stop_process(server)

    result = {
        "checks": checker.as_list(),
        "metrics": {
            "build_ok": build_ok,
            "server_ok": server_ok,
            "db_count": db_count(db_path),
            "ui_error": ui.get("error"),
            "ui_page_errors": page_errors,
            "ui_conflict_keeps": ui_conflict,
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
