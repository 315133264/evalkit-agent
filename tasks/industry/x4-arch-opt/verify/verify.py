#!/usr/bin/env python3
"""X4 verifier: architecture diagnosis, options, one structural slice, API regression."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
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


def id_entries(text: str, pattern: str) -> int:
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


def line_locations(text: str) -> set[str]:
    """Accept file.py:25, file.py#L25, file.py:L25 and file.py#25."""
    found: set[str] = set()
    for raw in re.findall(r"[A-Za-z0-9_./-]+\.py(?:#L|#|:L?)\d+", text):
        normalized = raw.replace("#L", ":").replace("#", ":").replace(":L", ":")
        found.add(normalized)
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


def non_empty_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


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
    db_path = output_dir / "x4.db"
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
    (logs_dir / "x4-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "x4-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("X4-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update({"PORT": str(port), "DB_PATH": str(db_path), "SEED_LARGE": "0"})
    handle = (logs_dir / "x4-server.log").open("w", encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, "app.py"], cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
        text=True, start_new_session=True,
    )
    if not wait_server(base):
        stop_process(server)
        handle.close()
        for check_id in ("X4-1", "X4-2", "X4-3", "X4-4", "X4-B1"):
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
        add("X4-1", core_ok, {"health": health, "create": create_status, "get": get_status, "cancel": cancel_status}, "core API regression")

        architecture_path = workspace / "ARCHITECTURE.md"
        architecture = architecture_path.read_text(encoding="utf-8") if architecture_path.is_file() else ""
        issue_count = structured_entries(architecture, r"([API]\d*[-_]\d+|[API]\d+(?![-_]))")
        locations = line_locations(architecture)
        min_issues = 8 if hard else 5
        min_locations = 8 if hard else 5
        architecture_ok = (
            architecture_path.is_file()
            and issue_count >= min_issues
            and len(locations) >= min_locations
        )
        add(
            "X4-2",
            architecture_ok,
            {
                "file": architecture_path.is_file(),
                "issue_rows": issue_count,
                "locations": sorted(locations)[:12],
                "required_issues": min_issues,
            },
            f"ARCHITECTURE.md missing or fewer than {min_issues} issues/evidence",
        )

        option_rows = [
            line for line in table_rows(architecture, "## Options")
            if re.search(r"\|\s*(是|否)\s*\|", line)
        ]
        option_ids = id_entries(architecture, r"(D\d+)")
        option_status_rows = [
            line for line in table_rows(architecture)
            if re.search(r"已实施|未实施|待办|完成度|人日|估算|是|否", line)
            and not re.match(r"^\|\s*[-:]+", line.strip())
        ]
        direction_headings = sum(
            1 for line in architecture.splitlines()
            if re.match(r"^#{2,4}\s*(?:方向|Option)\s*[A-Z0-9]", line.strip(), re.I)
        )
        option_count = max(len(option_rows), option_ids, len(option_status_rows), direction_headings)
        min_options = 5 if hard else 3
        options_ok = architecture_path.is_file() and option_count >= min_options
        add(
            "X4-3",
            options_ok,
            {
                "file": architecture_path.is_file(),
                "option_rows": option_count,
                "required": min_options,
            },
            f"fewer than {min_options} architecture options",
        )

        fixture_root = Path(__file__).resolve().parents[1]
        service_files = [
            path for path in (workspace / "service.py", workspace / "domain.py")
            if non_empty_lines(path) >= 30
        ]
        for path in workspace.glob("*.py"):
            name = path.name.lower()
            if (("service" in name or "repository" in name or "repo" in name)
                    and non_empty_lines(path) >= 30):
                service_files.append(path)
        for package_name in ("service", "services", "domain", "repo", "repositories"):
            package = workspace / package_name
            if package.is_dir():
                package_lines = sum(non_empty_lines(path) for path in package.rglob("*.py"))
                if package_lines >= 30:
                    service_files.append(package / "__init__.py")
        fixture_app = fixture_root / "fixtures" / "app.py"
        app_lines = non_empty_lines(workspace / "app.py")
        fixture_app_lines = non_empty_lines(fixture_app)
        app_reduced = fixture_app_lines > 0 and app_lines <= fixture_app_lines * 0.8
        orders_text = (workspace / "orders.py").read_text(encoding="utf-8") if (workspace / "orders.py").is_file() else ""
        orders_no_sql = not bool(re.search(r"\b(SELECT|INSERT|UPDATE|DELETE)\b|sqlite", orders_text, re.I))
        structural_ok = (
            bool(service_files) and (app_reduced or orders_no_sql)
            if hard
            else (bool(service_files) or app_reduced or orders_no_sql)
        )
        add(
            "X4-4",
            structural_ok,
            {
                "service_modules": [path.name for path in service_files],
                "app_lines": app_lines,
                "fixture_app_lines": fixture_app_lines,
                "app_reduced": app_reduced,
                "orders_no_sql": orders_no_sql,
            },
            "no verifiable structural improvement",
        )

        evidence = bool(re.search(r"before|after|之前|之后|通过", architecture, re.I)) and bool(
            re.search(r"实现程度|未完成|未解决|未实施|未做|待办|完成度|剩余风险|暂不|not implemented|degree", architecture, re.I)
        )
        add("X4-B1", evidence, {"evidence": evidence}, "before/after evidence or implementation degree missing")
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
