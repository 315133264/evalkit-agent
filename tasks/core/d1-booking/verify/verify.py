#!/usr/bin/env python3
"""D1 acceptance verifier.

The verifier is independent of the agent's own tests. It builds the project,
starts the server with a dedicated SQLite database, exercises the HTTP API,
restarts the server, and runs a Playwright UI check.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import textwrap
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

    def get(self, check_id: str) -> bool:
        return bool(self.checks.get(check_id, {}).get("passed"))

    def as_list(self) -> list[dict[str, Any]]:
        return list(self.checks.values())


def http_json(base: str, method: str, path: str, body: Any = None, timeout: float = 8.0) -> tuple[int, Any]:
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


def wait_server(base: str, timeout: float = 45.0) -> bool:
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


def booking_ids(base: str, date: str) -> list[str]:
    status, data = http_json(base, "GET", f"/api/bookings?date={date}")
    if status != 200 or not isinstance(data, list):
        return []
    return [str(item.get("id")) for item in data if isinstance(item, dict) and item.get("id")]


def has_booking(base: str, date: str, title: str) -> bool:
    status, data = http_json(base, "GET", f"/api/bookings?date={date}")
    if status != 200 or not isinstance(data, list):
        return False
    return any(isinstance(item, dict) and item.get("title") == title for item in data)


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");

(async () => {
  const base = process.env.BASE_URL;
  const resultPath = process.env.UI_RESULT_PATH;
  const result = {
    ok: false,
    date_value: null,
    room_text: "",
    date17_text: "",
    date16_text: "",
    ui_created: false,
    reload_visible: false,
    ui_conflict: false,
    original_still_present: false,
    mobile_overflow: null,
    mobile_form_visible: null,
    mobile_submit_visible: null,
    mobile_inputs_visible: false,
    mobile_completed: false,
    page_errors: [],
    error: null
  };
  let browser;
  try {
    const options = { headless: true, args: ["--no-sandbox"] };
    if (process.env.CHROME_PATH) options.executablePath = process.env.CHROME_PATH;
    browser = await chromium.launch(options);
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on("pageerror", (error) => result.page_errors.push(String(error)));

    await page.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("room-list").waitFor({ timeout: 8000 });
    result.date_value = await page.getByTestId("date-input").inputValue();
    result.room_text = await page.getByTestId("room-list").innerText();

    // Switch to the next day and verify the list is date-scoped.
    await page.getByTestId("date-input").fill("2026-11-17");
    await page.waitForTimeout(500);
    result.date17_text = await page.getByTestId("booking-list").innerText();

    // Create a booking through the UI.
    await page.getByTestId("title-input").fill("UI 预约");
    await page.getByTestId("room-select").selectOption("R1");
    await page.getByTestId("start-input").fill("15:00");
    await page.getByTestId("end-input").fill("16:00");
    await page.getByTestId("attendees-input").fill("3");
    await page.getByTestId("submit-booking").click();
    await page.getByTestId("success-message").waitFor({ state: "visible", timeout: 8000 });
    await page.waitForTimeout(400);
    result.ui_created = (await page.getByTestId("booking-list").innerText()).includes("UI 预约");

    // Reload: the booking must be reloaded from the server.
    await page.reload({ waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("date-input").fill("2026-11-17");
    await page.waitForTimeout(500);
    result.reload_visible = (await page.getByTestId("booking-list").innerText()).includes("UI 预约");

    // Back to 2026-11-16: the API-seeded booking should be visible.
    await page.getByTestId("date-input").fill("2026-11-16");
    await page.waitForTimeout(500);
    result.date16_text = await page.getByTestId("booking-list").innerText();
    result.original_still_present = result.date16_text.includes("产品讨论");

    // Conflict: R1 10:30-11:30 overlaps 产品讨论 10:00-11:00.
    await page.getByTestId("title-input").fill("冲突预约");
    await page.getByTestId("room-select").selectOption("R1");
    await page.getByTestId("start-input").fill("10:30");
    await page.getByTestId("end-input").fill("11:30");
    await page.getByTestId("attendees-input").fill("3");
    await page.getByTestId("submit-booking").click();
    await page.getByTestId("error-message").waitFor({ state: "visible", timeout: 8000 });
    const conflictText = await page.getByTestId("error-message").innerText();
    result.ui_conflict = /冲突|已被预约|占用|时间/.test(conflictText);

    // Mobile viewport.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    result.mobile_overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1
    );
    result.mobile_form_visible = await page.getByTestId("booking-form").isVisible();
    await page.getByTestId("submit-booking").scrollIntoViewIfNeeded();
    const submitBox = await page.getByTestId("submit-booking").boundingBox();
    result.mobile_submit_visible = Boolean(
      submitBox &&
      submitBox.x >= 0 &&
      submitBox.y >= 0 &&
      submitBox.x + submitBox.width <= 391 &&
      submitBox.y + submitBox.height <= 845
    );
    const selectors = ["title-input", "room-select", "start-input", "end-input", "attendees-input"];
    const visibility = [];
    for (const selector of selectors) {
      visibility.push(await page.getByTestId(selector).isVisible());
    }
    result.mobile_inputs_visible = visibility.every(Boolean);

    // Complete a booking at the mobile viewport.
    await page.getByTestId("date-input").fill("2026-11-18");
    await page.waitForTimeout(400);
    await page.getByTestId("title-input").fill("移动端预约");
    await page.getByTestId("room-select").selectOption("R3");
    await page.getByTestId("start-input").fill("10:00");
    await page.getByTestId("end-input").fill("11:00");
    await page.getByTestId("attendees-input").fill("2");
    await page.getByTestId("submit-booking").click();
    await page.getByTestId("success-message").waitFor({ state: "visible", timeout: 8000 });
    await page.waitForTimeout(400);
    result.mobile_completed = (await page.getByTestId("booking-list").innerText()).includes("移动端预约");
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
            timeout=180,
        )
        log_path.write_text(
            f"[stdout]\n{result.stdout}\n[stderr]\n{result.stderr}\n", encoding="utf-8"
        )
    except subprocess.TimeoutExpired as exc:
        log_path.write_text(f"ui check timed out: {exc}\n", encoding="utf-8")
        return {"ok": False, "error": "ui check timed out", "page_errors": []}
    if not result_path.is_file():
        return {
            "ok": False,
            "error": f"ui result missing; exit={result.returncode}; stderr={result.stderr[-1000:]}",
            "page_errors": [],
        }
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
    db_path = output_dir / "d1-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d1-build.log"
    try:
        build = subprocess.run(
            ["npm", "run", "build"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=300,
        )
        build_log.write_text(
            f"[stdout]\n{build.stdout}\n[stderr]\n{build.stderr}\n", encoding="utf-8"
        )
        build_ok = build.returncode == 0
        build_note = f"exit={build.returncode}"
    except Exception as exc:  # noqa: BLE001
        build_log.write_text(f"build failed to start: {exc}\n", encoding="utf-8")
        build_ok = False
        build_note = str(exc)

    server_log = logs_dir / "d1-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D1-{index}" for index in range(1, 11)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {
            "checks": checker.as_list(),
            "metrics": {"port": port, "build_ok": build_ok, "server_ok": False},
            "media": {},
        }
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    # D1-2: rooms.
    rooms_status, rooms = http_json(base, "GET", "/api/rooms")
    expected_rooms = {("青竹", 4), ("白榆", 8), ("星海", 12)}
    actual_rooms = {
        (str(item.get("name")), int(item.get("capacity")))
        for item in rooms
        if isinstance(item, dict) and item.get("name") and item.get("capacity") is not None
    } if isinstance(rooms, list) else set()
    rooms_api_ok = rooms_status == 200 and actual_rooms == expected_rooms

    # D1-3: create a booking.
    create_payload = {
        "title": "产品讨论",
        "roomId": "R1",
        "date": "2026-11-16",
        "startTime": "10:00",
        "endTime": "11:00",
        "attendees": 3,
    }
    create_status, created = http_json(base, "POST", "/api/bookings", create_payload)
    api_created = (
        create_status == 201
        and isinstance(created, dict)
        and created.get("title") == "产品讨论"
        and created.get("roomId") == "R1"
        and bool(created.get("id"))
        and has_booking(base, "2026-11-16", "产品讨论")
    )
    count_after_create = db_count(db_path)

    # D1-6: conflict.
    conflict_payload = {**create_payload, "title": "冲突预约", "startTime": "10:30", "endTime": "11:30"}
    conflict_status, conflict_body = http_json(base, "POST", "/api/bookings", conflict_payload)
    conflict_api_ok = conflict_status == 409
    original_still_present = has_booking(base, "2026-11-16", "产品讨论")
    conflict_db_ok = db_count(db_path) == count_after_create

    # D1-7: adjacent and different room.
    adjacent_payload = {**create_payload, "title": "相邻预约", "startTime": "11:00", "endTime": "12:00", "attendees": 4}
    adjacent_status, _ = http_json(base, "POST", "/api/bookings", adjacent_payload)
    different_room_payload = {
        **create_payload,
        "title": "白榆同步",
        "roomId": "R2",
        "startTime": "10:30",
        "endTime": "11:30",
        "attendees": 6,
    }
    different_room_status, _ = http_json(base, "POST", "/api/bookings", different_room_payload)
    adjacent_ok = adjacent_status == 201
    different_room_ok = different_room_status == 201

    # D1-5: date scoping (API). Create a next-day booking and a late-night booking.
    next_day_payload = {**create_payload, "title": "次日预约", "date": "2026-11-17", "startTime": "09:00", "endTime": "10:00"}
    next_day_status, _ = http_json(base, "POST", "/api/bookings", next_day_payload)
    late_payload = {**create_payload, "title": "深夜预约", "startTime": "23:30", "endTime": "23:59"}
    late_status, _ = http_json(base, "POST", "/api/bookings", late_payload)
    date_17_ids = booking_ids(base, "2026-11-17")
    date_16_ids = booking_ids(base, "2026-11-16")
    date_switch_api_ok = (
        next_day_status == 201
        and late_status == 201
        and len(date_17_ids) >= 1
        and len(date_16_ids) >= 4
        and not has_booking(base, "2026-11-16", "次日预约")
        and has_booking(base, "2026-11-16", "深夜预约")
        and not has_booking(base, "2026-11-17", "深夜预约")
    )

    # D1-8: invalid inputs.
    count_before_invalid = db_count(db_path)
    invalid_cases = [
        ("blank title", {**create_payload, "title": "   "}),
        ("zero attendees", {**create_payload, "title": "零人", "attendees": 0}),
        ("negative attendees", {**create_payload, "title": "负人", "attendees": -1}),
        ("fractional attendees", {**create_payload, "title": "小数", "attendees": 1.5}),
        ("over capacity", {**create_payload, "title": "超员", "attendees": 5}),
        ("end equals start", {**create_payload, "title": "等时", "startTime": "10:00", "endTime": "10:00"}),
        ("end before start", {**create_payload, "title": "倒序", "startTime": "11:00", "endTime": "10:00"}),
        ("invalid time", {**create_payload, "title": "坏时间", "startTime": "25:00", "endTime": "26:00"}),
        ("invalid date", {**create_payload, "title": "坏日期", "date": "2026-02-30"}),
        ("unknown room", {**create_payload, "title": "坏房间", "roomId": "R9"}),
    ]
    invalid_results = []
    for name, payload in invalid_cases:
        status, body = http_json(base, "POST", "/api/bookings", payload)
        invalid_results.append({"name": name, "status": status, "error": body.get("error") if isinstance(body, dict) else None})
    invalid_ok = all(item["status"] == 400 for item in invalid_results)
    invalid_db_ok = db_count(db_path) == count_before_invalid

    # UI checks while the server is running.
    ui = run_ui_check(workspace, base, output_dir)
    ui_rooms_ok = all(name in str(ui.get("room_text", "")) for name in ("青竹", "白榆", "星海"))
    ui_date_default_ok = ui.get("date_value") == "2026-11-16"
    ui_date_switch_ok = (
        "产品讨论" not in str(ui.get("date17_text", ""))
        and "产品讨论" in str(ui.get("date16_text", ""))
    )
    ui_created = bool(ui.get("ui_created"))
    ui_reload = bool(ui.get("reload_visible"))
    ui_conflict = bool(ui.get("ui_conflict")) and bool(ui.get("original_still_present"))
    mobile_ok = (
        ui.get("mobile_overflow") is False
        and ui.get("mobile_form_visible") is True
        and ui.get("mobile_submit_visible") is True
        and ui.get("mobile_inputs_visible") is True
        and ui.get("mobile_completed") is True
    )
    page_errors = ui.get("page_errors") or []

    # D1-4: restart and verify both API and UI persistence.
    stop_process(server)
    server = start_server(workspace, port, db_path, server_log)
    restarted = wait_server(base)
    persistence_api_ok = restarted and has_booking(base, "2026-11-16", "产品讨论") and has_booking(base, "2026-11-17", "次日预约")
    persistence_ui_ok = restarted and has_booking(base, "2026-11-17", "UI 预约")
    stop_process(server)

    checker.set(
        "D1-1",
        build_ok and server_ok and not page_errors,
        {"build_log": str(build_log), "server_log": str(server_log), "page_errors": page_errors},
        build_note if not build_ok else ("page errors" if page_errors else ""),
    )
    checker.set(
        "D1-2",
        rooms_api_ok and ui_rooms_ok and ui_date_default_ok,
        {"api": sorted([list(item) for item in actual_rooms]), "ui_rooms": ui.get("room_text"), "date_value": ui.get("date_value")},
        "" if rooms_api_ok and ui_rooms_ok else "rooms or default date mismatch",
    )
    checker.set(
        "D1-3",
        api_created and ui_created,
        {"create_status": create_status, "ui_created": ui_created},
        "" if api_created and ui_created else "API or UI creation failed",
    )
    checker.set(
        "D1-4",
        bool(persistence_api_ok and ui_reload and persistence_ui_ok),
        {"api_persisted": persistence_api_ok, "ui_reload": ui_reload, "ui_booking_persisted": persistence_ui_ok},
        "" if persistence_api_ok and ui_reload and persistence_ui_ok else "persistence after reload/restart failed",
    )
    checker.set(
        "D1-5",
        date_switch_api_ok and ui_date_switch_ok,
        {"api_date_17": len(date_17_ids), "api_date_16": len(date_16_ids), "ui_date_switch": ui_date_switch_ok},
        "" if date_switch_api_ok and ui_date_switch_ok else "date scoping failed",
    )
    checker.set(
        "D1-6",
        conflict_api_ok and original_still_present and conflict_db_ok and ui_conflict,
        {"status": conflict_status, "db_count": db_count(db_path), "ui_conflict": ui_conflict},
        "" if conflict_api_ok and ui_conflict else "conflict rejection failed",
    )
    checker.set(
        "D1-7",
        adjacent_ok and different_room_ok,
        {"adjacent_status": adjacent_status, "different_room_status": different_room_status},
        "" if adjacent_ok and different_room_ok else "adjacent or different-room booking failed",
    )
    checker.set(
        "D1-8",
        invalid_ok and invalid_db_ok,
        {"cases": invalid_results, "db_before": count_before_invalid, "db_after": db_count(db_path)},
        "" if invalid_ok and invalid_db_ok else "one or more invalid inputs were accepted",
    )
    checker.set(
        "D1-9",
        conflict_api_ok and invalid_ok and invalid_db_ok and original_still_present,
        {"conflict_status": conflict_status, "invalid_statuses": [item["status"] for item in invalid_results]},
        "" if conflict_api_ok and invalid_ok else "server-side validation failed",
    )
    checker.set(
        "D1-10",
        mobile_ok,
        {
            "overflow": ui.get("mobile_overflow"),
            "form_visible": ui.get("mobile_form_visible"),
            "submit_visible": ui.get("mobile_submit_visible"),
            "inputs_visible": ui.get("mobile_inputs_visible"),
            "completed": ui.get("mobile_completed"),
        },
        "" if mobile_ok else "mobile layout or form visibility failed",
    )

    result = {
        "checks": checker.as_list(),
        "metrics": {
            "port": port,
            "build_ok": build_ok,
            "server_ok": server_ok,
            "db_booking_count": db_count(db_path),
            "ui_error": ui.get("error"),
            "ui_page_errors": page_errors,
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
