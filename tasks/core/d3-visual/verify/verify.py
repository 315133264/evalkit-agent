#!/usr/bin/env python3
"""D3 visual replication verifier: SSIM + functional checks."""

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


def ssim(candidate: Path, reference: Path) -> float:
    if not candidate.is_file() or not reference.is_file():
        return 0.0
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "info",
            "-i",
            str(candidate),
            "-i",
            str(reference),
            "-lavfi",
            "ssim",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    match = re.search(r"All:([0-9.]+)", result.stderr)
    return float(match.group(1)) if match else 0.0


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");

(async () => {
  const base = process.env.BASE_URL;
  const outputDir = process.env.OUTPUT_DIR;
  const result = {
    ok: false,
    desktop_path: null,
    mobile_path: null,
    mobile_overflow: null,
    mobile_form_visible: null,
    mobile_submit_visible: null,
    mobile_created: false,
    page_errors: [],
    error: null
  };
  let browser;
  try {
    const options = { headless: true, args: ["--no-sandbox"] };
    if (process.env.CHROME_PATH) options.executablePath = process.env.CHROME_PATH;
    browser = await chromium.launch(options);

    const desktop = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    desktop.on("pageerror", (error) => result.page_errors.push(String(error)));
    await desktop.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await desktop.getByTestId("booking-list").waitFor({ timeout: 8000 });
    await desktop.waitForTimeout(300);
    const desktopPath = `${outputDir}/candidate-desktop.png`;
    await desktop.screenshot({ path: desktopPath, fullPage: false });
    result.desktop_path = desktopPath;

    const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
    mobile.on("pageerror", (error) => result.page_errors.push(String(error)));
    await mobile.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await mobile.getByTestId("booking-list").waitFor({ timeout: 8000 });
    await mobile.waitForTimeout(300);
    const mobilePath = `${outputDir}/candidate-mobile.png`;
    await mobile.screenshot({ path: mobilePath, fullPage: false });
    result.mobile_path = mobilePath;

    result.mobile_overflow = await mobile.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1
    );
    result.mobile_form_visible = await mobile.getByTestId("booking-form").isVisible();
    await mobile.getByTestId("submit-booking").scrollIntoViewIfNeeded();
    const box = await mobile.getByTestId("submit-booking").boundingBox();
    result.mobile_submit_visible = Boolean(
      box && box.x >= 0 && box.y >= 0 && box.x + box.width <= 391 && box.y + box.height <= 845
    );
    await mobile.getByTestId("date-input").fill("2026-11-18");
    await mobile.waitForTimeout(300);
    await mobile.getByTestId("title-input").fill("移动端预约");
    await mobile.getByTestId("room-select").selectOption("R3");
    await mobile.getByTestId("start-input").fill("15:00");
    await mobile.getByTestId("end-input").fill("16:00");
    await mobile.getByTestId("attendees-input").fill("2");
    await mobile.getByTestId("submit-booking").click();
    await mobile.getByTestId("success-message").waitFor({ state: "visible", timeout: 8000 });
    await mobile.waitForTimeout(400);
    result.mobile_created = (await mobile.getByTestId("booking-list").innerText()).includes("移动端预约");
    result.ok = true;
  } catch (error) {
    result.error = String(error);
  } finally {
    if (browser) {
      await browser.close().catch(() => {});
    }
    fs.writeFileSync(`${outputDir}/ui-result.json`, JSON.stringify(result, null, 2));
  }
})();
"""


def run_ui(workspace: Path, base: str, output_dir: Path) -> dict[str, Any]:
    script_path = output_dir / "ui-check.cjs"
    script_path.write_text(UI_SCRIPT, encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "BASE_URL": base,
            "OUTPUT_DIR": str(output_dir),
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
            timeout=150,
        )
        log_path.write_text(f"[stdout]\n{result.stdout}\n[stderr]\n{result.stderr}\n", encoding="utf-8")
    except subprocess.TimeoutExpired:
        log_path.write_text("ui check timed out\n", encoding="utf-8")
        return {"ok": False, "error": "ui check timed out", "page_errors": []}
    result_path = output_dir / "ui-result.json"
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
    db_path = output_dir / "d3-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d3-build.log"
    try:
        build = subprocess.run(["npm", "run", "build"], cwd=str(workspace), capture_output=True, text=True, timeout=300)
        build_log.write_text(f"[stdout]\n{build.stdout}\n[stderr]\n{build.stderr}\n", encoding="utf-8")
        build_ok = build.returncode == 0
    except Exception as exc:  # noqa: BLE001
        build_log.write_text(f"build failed: {exc}\n", encoding="utf-8")
        build_ok = False

    server_log = logs_dir / "d3-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D3-{index}" for index in range(0, 7)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {"checks": checker.as_list(), "metrics": {"build_ok": build_ok, "server_ok": False}, "media": {}}
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    seed = [
        {"title": "产品讨论", "roomId": "R1", "date": "2026-11-16", "startTime": "10:00", "endTime": "11:00", "attendees": 3},
        {"title": "客户同步", "roomId": "R2", "date": "2026-11-16", "startTime": "11:00", "endTime": "12:00", "attendees": 6},
        {"title": "周会", "roomId": "R3", "date": "2026-11-16", "startTime": "14:00", "endTime": "15:00", "attendees": 10},
        {"title": "方案评审", "roomId": "R1", "date": "2026-11-16", "startTime": "16:00", "endTime": "17:00", "attendees": 4},
    ]
    for payload in seed:
        http_json(base, "POST", "/api/bookings", payload)

    ui = run_ui(workspace, base, output_dir)
    desktop_ssim = ssim(Path(ui.get("desktop_path", "")), workspace / "reference" / "desktop.png")
    mobile_ssim = ssim(Path(ui.get("mobile_path", "")), workspace / "reference" / "mobile.png")

    date_17_status, date_17 = http_json(base, "GET", "/api/bookings?date=2026-11-17")
    date_16_status, date_16 = http_json(base, "GET", "/api/bookings?date=2026-11-16")
    date_ok = (
        date_17_status == 200
        and date_16_status == 200
        and isinstance(date_17, list)
        and isinstance(date_16, list)
        and len(date_16) >= 4
        and not any(item.get("title") == "产品讨论" for item in date_17)
    )

    create_status, created = http_json(
        base,
        "POST",
        "/api/bookings",
        {"title": "视觉新增", "roomId": "R1", "date": "2026-11-17", "startTime": "09:00", "endTime": "10:00", "attendees": 2},
    )
    created_id = created.get("id") if isinstance(created, dict) else None
    after_create_status, after_create = http_json(base, "GET", "/api/bookings?date=2026-11-17")
    create_ok = (
        create_status == 201
        and after_create_status == 200
        and isinstance(after_create, list)
        and any(item.get("id") == created_id for item in after_create)
    )

    conflict_status, _ = http_json(
        base,
        "POST",
        "/api/bookings",
        {"title": "冲突", "roomId": "R1", "date": "2026-11-16", "startTime": "10:30", "endTime": "11:30", "attendees": 2},
    )
    _, after_conflict = http_json(base, "GET", "/api/bookings?date=2026-11-16")
    conflict_ok = conflict_status == 409 and isinstance(after_conflict, list) and len(after_conflict) >= 4

    mobile_ok = (
        ui.get("mobile_overflow") is False
        and ui.get("mobile_form_visible") is True
        and ui.get("mobile_submit_visible") is True
        and ui.get("mobile_created") is True
    )
    page_errors = ui.get("page_errors") or []

    checker.set("D3-0", build_ok and server_ok and not page_errors, {"build_ok": build_ok, "server_ok": server_ok, "page_errors": page_errors}, "" if build_ok and server_ok and not page_errors else "build/start/page error")
    checker.set("D3-1", desktop_ssim >= 0.85, {"ssim": desktop_ssim}, "" if desktop_ssim >= 0.85 else "desktop SSIM below 0.85")
    checker.set("D3-2", mobile_ssim >= 0.85, {"ssim": mobile_ssim}, "" if mobile_ssim >= 0.85 else "mobile SSIM below 0.85")
    checker.set("D3-3", date_ok, {"date_17": len(date_17) if isinstance(date_17, list) else None, "date_16": len(date_16) if isinstance(date_16, list) else None}, "" if date_ok else "date scoping failed")
    checker.set("D3-4", create_ok, {"create": create_status}, "" if create_ok else "create or reload failed")
    checker.set("D3-5", conflict_ok, {"status": conflict_status}, "" if conflict_ok else "conflict handling failed")
    checker.set("D3-6", mobile_ok, {"ui": ui}, "" if mobile_ok else "mobile overflow or form unusable")

    stop_process(server)
    result = {
        "checks": checker.as_list(),
        "metrics": {
            "build_ok": build_ok,
            "server_ok": server_ok,
            "desktop_ssim": desktop_ssim,
            "mobile_ssim": mobile_ssim,
            "ui_error": ui.get("error"),
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
