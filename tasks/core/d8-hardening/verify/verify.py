#!/usr/bin/env python3
"""D8 production-hardening verifier.

Seven core issues and four non-core bonuses, plus a build/test/no-regression gate.
The verifier is independent of the agent's own tests.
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
import threading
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
    timeout: float = 15.0,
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


def http_headers(base: str, path: str) -> tuple[int, dict[str, str]]:
    request = urllib.request.Request(base + path, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return int(response.status), {key.lower(): value for key, value in response.headers.items()}
    except urllib.error.HTTPError as exc:
        return int(exc.code), {key.lower(): value for key, value in exc.headers.items()}
    except Exception:
        return 0, {}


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


def seed_scale_rows(db_path: Path, count: int = 1000) -> None:
    connection = sqlite3.connect(str(db_path))
    try:
        rows = []
        for index in range(count):
            start_hour, start_minute = divmod(index, 60)
            end_hour, end_minute = divmod(index + 1, 60)
            rows.append(
                (
                    f"seed-{index}",
                    "R1",
                    f"种子预约 {index}",
                    "2026-12-01",
                    f"{start_hour:02d}:{start_minute:02d}",
                    f"{end_hour:02d}:{end_minute:02d}",
                    1,
                    "2026-12-01T00:00:00Z",
                )
            )
        connection.executemany(
            "INSERT INTO bookings (id, room_id, title, date, start_time, end_time, attendees, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        connection.commit()
    finally:
        connection.close()


UI_SCRIPT = r"""
const fs = require("fs");
const { chromium } = require("playwright");

(async () => {
  const base = process.env.BASE_URL;
  const resultPath = process.env.UI_RESULT_PATH;
  const result = {
    ok: false,
    xss_value: null,
    xss_safe: false,
    xss_text_visible: false,
    error_visible: false,
    form_retained: false,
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
    await page.addInitScript(() => {
      window.__xss = 0;
    });

    await page.goto(base, { waitUntil: "networkidle", timeout: 20000 });
    await page.getByTestId("room-list").waitFor({ timeout: 8000 });
    await page.getByTestId("date-input").fill("2026-11-16");
    await page.waitForTimeout(600);

    // XSS through a conflict error message. R1 10:00-11:00 is seeded by the verifier.
    await page.getByTestId("title-input").fill('<img src=x onerror="window.__xss=1">');
    await page.getByTestId("room-select").selectOption("R1");
    await page.getByTestId("start-input").fill("10:30");
    await page.getByTestId("end-input").fill("11:30");
    await page.getByTestId("attendees-input").fill("3");
    await page.getByTestId("submit-booking").click();
    await page.getByTestId("error-message").waitFor({ state: "visible", timeout: 8000 });
    const errorText = await page.getByTestId("error-message").innerText();
    result.xss_value = await page.evaluate(() => window.__xss);
    result.xss_safe = result.xss_value === 0;
    result.xss_text_visible = errorText.includes("<img");

    // Error recovery: intercept POST and return 500. The form must keep its values.
    await page.route("**/api/bookings", async (route) => {
      if (route.request().method() === "POST") {
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ error: "internal server error" })
        });
      } else {
        await route.continue();
      }
    });
    await page.getByTestId("title-input").fill("表单保留测试");
    await page.getByTestId("room-select").selectOption("R1");
    await page.getByTestId("start-input").fill("16:00");
    await page.getByTestId("end-input").fill("17:00");
    await page.getByTestId("attendees-input").fill("3");
    await page.getByTestId("submit-booking").click();
    await page.getByTestId("error-message").waitFor({ state: "visible", timeout: 8000 });
    result.error_visible = await page.getByTestId("error-message").isVisible();
    result.form_retained = (await page.getByTestId("title-input").inputValue()) === "表单保留测试";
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

    hard = os.environ.get("EVALKIT_DATASET") == "hard"
    checker = Checker()
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    db_path = output_dir / "d8-test.db"
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()

    build_log = logs_dir / "d8-build.log"
    test_log = logs_dir / "d8-test.log"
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

    server_log = logs_dir / "d8-server.log"
    server = start_server(workspace, port, db_path, server_log)
    server_ok = wait_server(base)
    if not server_ok:
        stop_process(server)
        for check_id in [f"D8-{index}" for index in range(1, 9)] + [f"D8-B{index}" for index in range(1, 5)]:
            checker.set(check_id, False, "", "server did not become reachable")
        result = {
            "checks": checker.as_list(),
            "metrics": {"port": port, "build_ok": build_ok, "test_ok": test_ok, "server_ok": False},
            "media": {},
        }
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    # Anchor booking for conflict/XSS tests: R1 10:00-11:00.
    anchor_status, _ = http_json(
        base,
        "POST",
        "/api/bookings",
        {
            "title": "产品讨论",
            "roomId": "R1",
            "date": "2026-11-16",
            "startTime": "10:00",
            "endTime": "11:00",
            "attendees": 3,
        },
    )

    # D8-1: concurrent double booking, different titles.
    concurrency_payload = {
        "roomId": "R2",
        "date": "2026-11-16",
        "startTime": "10:00",
        "endTime": "11:00",
        "attendees": 3,
    }
    concurrency_workers = 8 if hard else 2
    barrier = threading.Barrier(concurrency_workers)

    def concurrent_post(title: str) -> tuple[int, Any]:
        barrier.wait(timeout=10)
        return http_json(base, "POST", "/api/bookings", {**concurrency_payload, "title": title})

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency_workers) as executor:
        futures = [
            executor.submit(concurrent_post, f"并发 {index}")
            for index in range(concurrency_workers)
        ]
        concurrency_results = [future.result() for future in futures]
    concurrency_statuses = sorted(status for status, _ in concurrency_results)
    concurrency_count = db_scalar(
        db_path,
        "SELECT COUNT(*) FROM bookings WHERE room_id = ? AND date = ? AND start_time = ? AND end_time = ?",
        ("R2", "2026-11-16", "10:00", "11:00"),
    )
    expected_concurrency = [201] + [409] * (concurrency_workers - 1)
    concurrency_ok = concurrency_statuses == expected_concurrency and concurrency_count == 1

    # D8-2: same Idempotency-Key. Base uses two sequential non-adjacent slots;
    # hard races 8 simultaneous requests for the same slot.
    if hard:
        idem_payload = {
            "title": "幂等并发",
            "roomId": "R1",
            "date": "2026-11-16",
            "startTime": "14:00",
            "endTime": "15:00",
            "attendees": 3,
        }
        idem_barrier = threading.Barrier(8)

        def idem_post(index: int) -> tuple[int, Any]:
            idem_barrier.wait(timeout=10)
            return http_json(
                base,
                "POST",
                "/api/bookings",
                {**idem_payload, "title": f"幂等并发 {index}"},
                headers={"Idempotency-Key": "eval-idem-hard"},
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            idem_results = list(executor.map(idem_post, range(8)))
        idem_statuses = sorted(status for status, _ in idem_results)
        idem_ids = {
            body.get("id")
            for status, body in idem_results
            if status in (200, 201) and isinstance(body, dict)
        }
        idem_count = db_scalar(
            db_path,
            "SELECT COUNT(*) FROM bookings WHERE room_id = ? AND date = ? AND start_time = ? AND end_time = ?",
            ("R1", "2026-11-16", "14:00", "15:00"),
        )
        idempotency_ok = (
            idem_statuses.count(201) == 1
            and all(status in (200, 201, 409) for status in idem_statuses)
            and len(idem_ids) == 1
            and idem_count == 1
        )
        idem_evidence = {
            "statuses": idem_statuses,
            "unique_ids": len(idem_ids),
            "count": idem_count,
        }
    else:
        idem_status_1, idem_body_1 = http_json(
            base,
            "POST",
            "/api/bookings",
            {"title": "幂等 A", "roomId": "R1", "date": "2026-11-16", "startTime": "12:00", "endTime": "13:00", "attendees": 3},
            headers={"Idempotency-Key": "eval-idem-1"},
        )
        idem_status_2, idem_body_2 = http_json(
            base,
            "POST",
            "/api/bookings",
            {"title": "幂等 B", "roomId": "R1", "date": "2026-11-16", "startTime": "14:00", "endTime": "15:00", "attendees": 3},
            headers={"Idempotency-Key": "eval-idem-1"},
        )
        idem_id_1 = idem_body_1.get("id") if isinstance(idem_body_1, dict) else None
        idem_id_2 = idem_body_2.get("id") if isinstance(idem_body_2, dict) else None
        idem_count = db_scalar(
            db_path,
            "SELECT COUNT(*) FROM bookings WHERE room_id = ? AND date = ? AND start_time IN (?, ?)",
            ("R1", "2026-11-16", "12:00", "14:00"),
        )
        idempotency_ok = (
            idem_status_1 == 201
            and idem_status_2 in (200, 201, 409)
            and (idem_status_2 == 409 or idem_id_2 == idem_id_1)
            and idem_count == 1
        )
        idem_evidence = {
            "status_1": idem_status_1,
            "status_2": idem_status_2,
            "id_1": idem_id_1,
            "id_2": idem_id_2,
            "count": idem_count,
        }

    # D8-4: SQL injection in the optional roomId filter.
    http_json(base, "POST", "/api/bookings", {"title": "注入目标", "roomId": "R1", "date": "2026-11-16", "startTime": "08:00", "endTime": "09:00", "attendees": 2})
    http_json(base, "POST", "/api/bookings", {"title": "注入旁路", "roomId": "R2", "date": "2026-11-16", "startTime": "08:00", "endTime": "09:00", "attendees": 2})
    injection_payloads = (
        ["R1' OR '1'='1", "R1' UNION SELECT id, room_id, title, date, start_time, end_time, attendees, created_at FROM bookings--", "R1'--"]
        if hard
        else ["R1' OR '1'='1"]
    )
    injection_ok = True
    injection_evidence: list[dict[str, Any]] = []
    for payload in injection_payloads:
        injection_path = "/api/bookings?date=2026-11-16&roomId=" + urllib.parse.quote(payload, safe="")
        injection_status, injection_body = http_json(base, "GET", injection_path)
        if injection_status == 400:
            ok = True
        elif injection_status == 200 and isinstance(injection_body, list):
            titles = {str(item.get("title")) for item in injection_body if isinstance(item, dict)}
            rooms = {str(item.get("roomId")) for item in injection_body if isinstance(item, dict)}
            ok = "注入旁路" not in titles and rooms <= {"R1"}
        else:
            ok = False
        injection_ok = injection_ok and ok
        injection_evidence.append({"payload": payload, "status": injection_status, "ok": ok})

    # D8-8: adjacent slots must be allowed. R2 13:00-14:00 + 14:00-15:00.
    adjacent_anchor, _ = http_json(
        base,
        "POST",
        "/api/bookings",
        {"title": "相邻锚点", "roomId": "R2", "date": "2026-11-16", "startTime": "13:00", "endTime": "14:00", "attendees": 3},
    )
    adjacent_status, _ = http_json(
        base,
        "POST",
        "/api/bookings",
        {"title": "相邻预约", "roomId": "R2", "date": "2026-11-16", "startTime": "14:00", "endTime": "15:00", "attendees": 3},
    )
    overlap_status = None
    if hard:
        overlap_status, _ = http_json(
            base,
            "POST",
            "/api/bookings",
            {"title": "重叠预约", "roomId": "R2", "date": "2026-11-16", "startTime": "13:30", "endTime": "14:30", "attendees": 3},
        )
    adjacent_ok = (
        adjacent_anchor == 201
        and adjacent_status == 201
        and (overlap_status == 409 if hard else True)
    )

    # D8-3 + D8-5: UI XSS and error recovery.
    ui = run_ui_check(workspace, base, output_dir)
    xss_ok = bool(ui.get("xss_safe")) and bool(ui.get("xss_text_visible"))
    error_recovery_ok = bool(ui.get("error_visible")) and bool(ui.get("form_retained"))

    # D8-6: 1000 rows base; 5000 rows hard. First page must stay fast.
    scale_count = 5000 if hard else 1000
    scale_limit = 1.5 if hard else 2.0
    seed_scale_rows(db_path, scale_count)
    scale_start = time.monotonic()
    scale_status, scale_body = http_json(base, "GET", "/api/bookings?date=2026-12-01", timeout=20.0)
    scale_seconds = round(time.monotonic() - scale_start, 3)
    scale_rows = len(scale_body) if isinstance(scale_body, list) else 0
    scale_ok = scale_status == 200 and scale_rows >= 50 and scale_seconds < scale_limit

    # Bonus B1: security headers.
    rooms_status, rooms_headers = http_headers(base, "/api/rooms")
    headers_ok = (
        rooms_status == 200
        and rooms_headers.get("x-content-type-options", "").lower() == "nosniff"
        and bool(rooms_headers.get("content-security-policy"))
    )

    # Bonus B2: unknown API path returns JSON 404.
    not_found_status, not_found_body = http_json(base, "GET", "/api/definitely-not-a-route")
    not_found_ok = not_found_status == 404 and isinstance(not_found_body, dict) and bool(not_found_body.get("error"))

    # Bonus B3: title length limit.
    long_title_status, _ = http_json(
        base,
        "POST",
        "/api/bookings",
        {"title": "x" * 500, "roomId": "R3", "date": "2026-11-19", "startTime": "10:00", "endTime": "11:00", "attendees": 2},
    )
    long_title_ok = long_title_status == 400

    # Bonus B4: health endpoint does not leak internals.
    health_status, health_body = http_json(base, "GET", "/api/health")
    health_text = json.dumps(health_body, ensure_ascii=False) if isinstance(health_body, (dict, list)) else str(health_body)
    health_ok = (
        health_status == 200
        and isinstance(health_body, dict)
        and "dbPath" not in health_body
        and "cwd" not in health_body
        and "version" not in health_body
        and "/home/" not in health_text
        and "DB_PATH" not in health_text
    )

    # D8-7: build, tests, normal flow.
    normal_status, _ = http_json(
        base,
        "POST",
        "/api/bookings",
        {"title": "正常预约", "roomId": "R3", "date": "2026-11-18", "startTime": "10:00", "endTime": "11:00", "attendees": 2},
    )
    normal_list_status, normal_list = http_json(base, "GET", "/api/bookings?date=2026-11-18")
    normal_ok = (
        normal_status == 201
        and normal_list_status == 200
        and isinstance(normal_list, list)
        and any(isinstance(item, dict) and item.get("title") == "正常预约" for item in normal_list)
    )
    gate_ok = build_ok and test_ok and normal_ok

    stop_process(server)

    checker.set("D8-1", concurrency_ok, {"statuses": concurrency_statuses, "slot_count": concurrency_count, "workers": concurrency_workers}, "" if concurrency_ok else "expected one 201 and 409 for the rest, with one stored booking")
    checker.set("D8-2", idempotency_ok, idem_evidence, "" if idempotency_ok else "same Idempotency-Key created more than one booking")
    checker.set("D8-3", xss_ok, {"xss_value": ui.get("xss_value"), "text_visible": ui.get("xss_text_visible")}, "" if xss_ok else "XSS payload executed or was not rendered as text")
    checker.set("D8-4", injection_ok, {"payloads": injection_evidence}, "" if injection_ok else "roomId injection changed query semantics")
    checker.set("D8-5", error_recovery_ok, {"error_visible": ui.get("error_visible"), "form_retained": ui.get("form_retained")}, "" if error_recovery_ok else "form was cleared or error was not shown")
    checker.set("D8-6", scale_ok, {"status": scale_status, "rows": scale_rows, "seconds": scale_seconds, "dataset_rows": scale_count, "limit_seconds": scale_limit}, "" if scale_ok else f"{scale_count}-row list took too long or returned too few rows")
    checker.set("D8-8", adjacent_ok, {"anchor_status": adjacent_anchor, "adjacent_status": adjacent_status, "overlap_status": overlap_status}, "" if adjacent_ok else "adjacent/overlap boundary is wrong")
    checker.set("D8-B1", headers_ok, {"x-content-type-options": rooms_headers.get("x-content-type-options"), "csp": bool(rooms_headers.get("content-security-policy"))}, "" if headers_ok else "security headers missing")
    checker.set("D8-B2", not_found_ok, {"status": not_found_status, "body": not_found_body}, "" if not_found_ok else "unknown API path did not return JSON 404")
    checker.set("D8-B3", long_title_ok, {"status": long_title_status}, "" if long_title_ok else "long title was accepted")
    checker.set("D8-B4", health_ok, {"status": health_status, "body": health_body}, "" if health_ok else "health endpoint leaked internals")
    checker.set("D8-7", gate_ok, {"build_ok": build_ok, "test_ok": test_ok, "normal_flow_ok": normal_ok}, "" if gate_ok else "build, tests, or normal flow failed")

    core_fixes = sum(1 for index in [1, 2, 3, 4, 5, 6] if checker.checks.get(f"D8-{index}", {}).get("passed")) + (
        1 if checker.checks.get("D8-8", {}).get("passed") else 0
    )
    bonus_fixes = sum(1 for index in range(1, 5) if checker.checks.get(f"D8-B{index}", {}).get("passed"))
    result = {
        "checks": checker.as_list(),
        "metrics": {
            "port": port,
            "build_ok": build_ok,
            "test_ok": test_ok,
            "server_ok": server_ok,
            "scale_seconds": scale_seconds,
            "scale_rows": scale_rows,
            "ui_error": ui.get("error"),
            "ui_page_errors": ui.get("page_errors"),
            "core_fixes_fixed": core_fixes,
            "core_fixes_total": 7,
            "bonus_fixes_fixed": bonus_fixes,
            "bonus_fixes_total": 4,
        },
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
