#!/usr/bin/env python3
"""D6 week-view / capacity-filter verifier."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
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


def create(base: str, payload: dict[str, Any]) -> tuple[int, Any]:
    return http_json(base, "POST", "/api/bookings", payload)


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");
(async () => {
  const result = { ok: false, week_options: 0, capacity_options: 0, next_week_ok: false, capacity_ok: false, page_errors: [], error: null };
  const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"], executablePath: process.env.CHROME_PATH || undefined });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    page.on("pageerror", (error) => result.page_errors.push(String(error)));
    await page.goto(process.env.BASE_URL, { waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("booking-list").waitFor({ timeout: 8000 });
    const weekSelect = page.getByTestId("week-select");
    const capacitySelect = page.getByTestId("capacity-filter");
    const weekOptions = await weekSelect.locator("option").allTextContents();
    const capacityOptions = await capacitySelect.locator("option").allTextContents();
    result.week_options = weekOptions.length;
    result.capacity_options = capacityOptions.length;
    const nextIndex = weekOptions.findIndex((text) => text.includes("下"));
    const currentIndex = weekOptions.findIndex((text) => text.includes("本") || text.includes("当前"));
    if (nextIndex >= 0) {
      await weekSelect.selectOption({ index: nextIndex });
      await page.waitForTimeout(600);
    }
    const nextText = await page.getByTestId("booking-list").innerText();
    result.next_week_ok = nextText.includes("下周 C") && !nextText.includes("本周 A");
    if (currentIndex >= 0) {
      await weekSelect.selectOption({ index: currentIndex });
      await page.waitForTimeout(500);
    }
    const fourIndex = capacityOptions.findIndex((text) => text.includes("4"));
    if (fourIndex >= 0) {
      await capacitySelect.selectOption({ index: fourIndex });
      await page.waitForTimeout(600);
    }
    const capacityText = await page.getByTestId("booking-list").innerText();
    result.capacity_ok = capacityText.includes("本周 A") && !capacityText.includes("本周 B");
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
    db_path = output_dir / "d6-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d6-build.log"
    test_log = logs_dir / "d6-test.log"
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

    server_log = logs_dir / "d6-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D6-{index}" for index in range(0, 8)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {"checks": checker.as_list(), "metrics": {"build_ok": build_ok, "test_ok": test_ok, "server_ok": False}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    seed = [
        {"title": "本周 A", "roomId": "R1", "date": "2026-11-16", "startTime": "10:00", "endTime": "11:00", "attendees": 2},
        {"title": "本周 B", "roomId": "R2", "date": "2026-11-17", "startTime": "10:00", "endTime": "11:00", "attendees": 2},
        {"title": "下周 C", "roomId": "R3", "date": "2026-11-23", "startTime": "10:00", "endTime": "11:00", "attendees": 2},
    ]
    for payload in seed:
        create(base, payload)

    status_week, week_body = http_json(base, "GET", "/api/bookings?weekStart=2026-11-16")
    week_titles = [item.get("title") for item in week_body] if isinstance(week_body, list) else []
    d6_1 = status_week == 200 and week_titles == ["本周 A", "本周 B"]
    checker.set("D6-1", d6_1, {"status": status_week, "titles": week_titles}, "" if d6_1 else "current week view wrong")

    status_next, next_body = http_json(base, "GET", "/api/bookings?weekStart=2026-11-23")
    next_titles = [item.get("title") for item in next_body] if isinstance(next_body, list) else []
    d6_2 = status_next == 200 and next_titles == ["下周 C"]
    checker.set("D6-2", d6_2, {"status": status_next, "titles": next_titles}, "" if d6_2 else "next week view wrong")

    status_cap, cap_body = http_json(base, "GET", "/api/bookings?weekStart=2026-11-16&capacity=8")
    cap_titles = [item.get("title") for item in cap_body] if isinstance(cap_body, list) else []
    d6_3 = status_cap == 200 and cap_titles == ["本周 B"]
    checker.set("D6-3", d6_3, {"status": status_cap, "titles": cap_titles}, "" if d6_3 else "capacity filter wrong")

    ui = run_ui(workspace, base, output_dir)
    d6_4 = int(ui.get("week_options", 0)) >= 2 and bool(ui.get("next_week_ok"))
    d6_5 = int(ui.get("capacity_options", 0)) >= 4 and bool(ui.get("capacity_ok"))
    checker.set("D6-4", d6_4, {"ui": ui}, "" if d6_4 else "week-select missing or not working")
    checker.set("D6-5", d6_5, {"ui": ui}, "" if d6_5 else "capacity-filter missing or not working")

    create_status, created = create(
        base,
        {"title": "新增", "roomId": "R1", "date": "2026-11-18", "startTime": "09:00", "endTime": "10:00", "attendees": 2},
    )
    created_id = created.get("id") if isinstance(created, dict) else None
    edit_status, edit_body = http_json(base, "PUT", f"/api/bookings/{created_id}", {
        "title": "新增-改", "roomId": "R1", "date": "2026-11-18", "startTime": "09:00", "endTime": "10:00", "attendees": 2
    })
    conflict_status, _ = create(
        base,
        {"title": "冲突", "roomId": "R1", "date": "2026-11-18", "startTime": "09:30", "endTime": "10:30", "attendees": 2},
    )
    d6_6 = create_status == 201 and edit_status == 200 and isinstance(edit_body, dict) and edit_body.get("title") == "新增-改" and conflict_status == 409
    checker.set("D6-6", d6_6, {"create": create_status, "edit": edit_status, "conflict": conflict_status}, "" if d6_6 else "existing create/edit/conflict regression")

    d6_7 = test_ok and test_count >= 15
    checker.set("D6-7", d6_7, {"test_ok": test_ok, "tests": test_count}, "" if d6_7 else "tests failed or fewer than 15")
    page_errors = ui.get("page_errors") or []
    checker.set("D6-0", build_ok and test_ok and server_ok and not page_errors, {"build_ok": build_ok, "test_ok": test_ok, "server_ok": server_ok, "page_errors": page_errors}, "" if build_ok and test_ok and server_ok else "build/test/start failed")

    stop_process(server)
    result = {
        "checks": checker.as_list(),
        "metrics": {"build_ok": build_ok, "test_ok": test_ok, "test_count": test_count, "server_ok": server_ok, "ui_error": ui.get("error")},
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
