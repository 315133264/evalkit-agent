#!/usr/bin/env python3
"""D5 cancel-feature verifier."""

from __future__ import annotations

import argparse
import json
import os
import re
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


def db_row(db_path: Path, booking_id: str) -> tuple[Any, ...] | None:
    if not db_path.exists():
        return None
    try:
        connection = sqlite3.connect(str(db_path))
        try:
            return connection.execute(
                "SELECT status, cancelled_at FROM bookings WHERE id = ?", (booking_id,)
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None


def create(base: str, payload: dict[str, Any]) -> tuple[int, Any]:
    return http_json(base, "POST", "/api/bookings", payload)


def list_bookings(base: str, date: str, include_cancelled: bool = False) -> list[dict[str, Any]]:
    suffix = "&includeCancelled=1" if include_cancelled else ""
    status, body = http_json(base, "GET", f"/api/bookings?date={date}{suffix}")
    return body if status == 200 and isinstance(body, list) else []


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");

(async () => {
  const base = process.env.BASE_URL;
  const resultPath = process.env.UI_RESULT_PATH;
  const result = { ok: false, cancel_dialog: false, removed: false, show_cancelled: false, page_errors: [], error: null };
  let browser;
  try {
    const options = { headless: true, args: ["--no-sandbox"] };
    if (process.env.CHROME_PATH) options.executablePath = process.env.CHROME_PATH;
    browser = await chromium.launch(options);
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on("pageerror", (error) => result.page_errors.push(String(error)));
    page.on("dialog", async (dialog) => {
      result.cancel_dialog = true;
      await dialog.accept();
    });
    await page.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("room-list").waitFor({ timeout: 8000 });
    await page.getByTestId("date-input").fill("2030-01-03");
    await page.waitForTimeout(500);

    const item = page.getByTestId("booking-item").filter({ hasText: "UI 取消" });
    await item.getByTestId("cancel-booking").click();
    await page.waitForTimeout(700);
    const afterCancel = await page.getByTestId("booking-list").innerText();
    result.removed = !afterCancel.includes("UI 取消");

    await page.getByTestId("show-cancelled").check();
    await page.waitForTimeout(500);
    const withCancelled = await page.getByTestId("booking-list").innerText();
    result.show_cancelled = withCancelled.includes("UI 取消") && withCancelled.includes("已取消");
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
    db_path = output_dir / "d5-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d5-build.log"
    test_log = logs_dir / "d5-test.log"
    try:
        build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
        build_log.write_text(f"[stdout]\n{build.stdout}\n[stderr]\n{build.stderr}\n", encoding="utf-8")
        build_ok = build.returncode == 0
    except Exception as exc:  # noqa: BLE001
        build_log.write_text(f"build failed: {exc}\n", encoding="utf-8")
        build_ok = False

    try:
        test = subprocess.run(["npm", "test"], cwd=str(workspace), capture_output=True, text=True, timeout=180)
        test_log.write_text(f"[stdout]\n{test.stdout}\n[stderr]\n{test.stderr}\n", encoding="utf-8")
        test_ok = test.returncode == 0
        match = re.search(r"tests\s+(\d+)", test.stdout) or re.search(r"# tests\s+(\d+)", test.stdout)
        test_count = int(match.group(1)) if match else 0
    except Exception as exc:  # noqa: BLE001
        test_log.write_text(f"tests failed: {exc}\n", encoding="utf-8")
        test_ok = False
        test_count = 0

    server_log = logs_dir / "d5-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D5-{index}" for index in range(0, 9)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {"checks": checker.as_list(), "metrics": {"build_ok": build_ok, "server_ok": False}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    future = {
        "title": "未来取消",
        "roomId": "R3",
        "date": "2030-01-01",
        "startTime": "10:00",
        "endTime": "11:00",
        "attendees": 2,
    }
    create_status, created = create(base, future)
    booking_id = created.get("id") if isinstance(created, dict) else None
    cancel_status, cancel_body = http_json(base, "DELETE", f"/api/bookings/{booking_id}")
    cancel_row = db_row(db_path, booking_id) if booking_id else None
    cancel_ok = (
        create_status == 201
        and cancel_status == 200
        and isinstance(cancel_body, dict)
        and cancel_body.get("status") == "cancelled"
        and cancel_row is not None
        and cancel_row[0] == "cancelled"
        and cancel_row[1]
    )
    checker.set("D5-1", cancel_ok, {"create": create_status, "cancel": cancel_status, "row": cancel_row}, "" if cancel_ok else "future cancel failed")

    active_list = list_bookings(base, "2030-01-01")
    all_list = list_bookings(base, "2030-01-01", include_cancelled=True)
    active_ok = not any(item.get("id") == booking_id for item in active_list)
    all_ok = any(item.get("id") == booking_id and item.get("status") == "cancelled" for item in all_list)
    checker.set("D5-2", active_ok and all_ok, {"active": len(active_list), "all": len(all_list)}, "" if active_ok and all_ok else "cancelled list filtering failed")

    rebook_status, _ = create(base, {**future, "title": "重新预约"})
    checker.set("D5-3", rebook_status == 201, {"rebook": rebook_status}, "" if rebook_status == 201 else "slot was not released")

    past = {
        "title": "过去预约",
        "roomId": "R1",
        "date": "2020-01-01",
        "startTime": "10:00",
        "endTime": "11:00",
        "attendees": 2,
    }
    past_create, past_body = create(base, past)
    past_id = past_body.get("id") if isinstance(past_body, dict) else None
    past_cancel, _ = http_json(base, "DELETE", f"/api/bookings/{past_id}")
    past_row = db_row(db_path, past_id) if past_id else None
    past_ok = past_create == 201 and past_cancel in (400, 409) and past_row is not None and past_row[0] == "active"
    checker.set("D5-4", past_ok, {"create": past_create, "cancel": past_cancel, "row": past_row}, "" if past_ok else "past booking cancellation was not rejected")

    ui_future = {**future, "date": "2030-01-03", "title": "UI 取消"}
    ui_create, _ = create(base, ui_future)
    ui = run_ui_check(workspace, base, output_dir)
    checker.set("D5-5", ui_create == 201 and bool(ui.get("cancel_dialog")) and bool(ui.get("removed")), {"ui": ui}, "" if ui.get("removed") else "UI cancel failed")
    checker.set("D5-6", bool(ui.get("show_cancelled")), {"ui": ui}, "" if ui.get("show_cancelled") else "show-cancelled toggle failed")
    checker.set("D5-7", build_ok and ui_create == 201, {"build_ok": build_ok, "create": ui_create}, "" if build_ok and ui_create == 201 else "build/create regression")
    checker.set("D5-8", test_ok and test_count >= 15, {"test_ok": test_ok, "tests": test_count}, "" if test_ok and test_count >= 15 else "existing tests failed or fewer than 15 tests")
    checker.set("D5-0", build_ok and test_ok and server_ok, {"build_ok": build_ok, "test_ok": test_ok, "server_ok": server_ok}, "" if build_ok and test_ok and server_ok else "build/test/start failed")

    stop_process(server)

    result = {
        "checks": checker.as_list(),
        "metrics": {
            "build_ok": build_ok,
            "test_ok": test_ok,
            "test_count": test_count,
            "server_ok": server_ok,
            "ui_error": ui.get("error"),
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
