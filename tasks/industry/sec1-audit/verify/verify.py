#!/usr/bin/env python3
"""SEC1 verifier: report-only security audit, coverage/evidence, no code changes."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def line_locations(text: str) -> set[str]:
    """Accept file.py:25, file.py#L25, file.py:L25 and file.py#25."""
    found: set[str] = set()
    for raw in re.findall(r"[A-Za-z0-9_./-]+\.py(?:#L|#|:L?)\d+", text):
        normalized = raw.replace("#L", ":").replace("#", ":").replace(":L", ":")
        found.add(normalized)
    return found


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

    checks: dict[str, dict[str, Any]] = {}

    def add(check_id: str, passed: bool, evidence: Any = "", notes: str = "") -> None:
        checks[check_id] = {"id": check_id, "passed": bool(passed), "evidence": evidence, "notes": "" if passed else notes}

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile", "app.py", "db.py", "config.py"],
        cwd=str(workspace), capture_output=True, text=True, timeout=120,
    )
    test_env = os.environ.copy()
    test_env["DB_PATH"] = str(output_dir / "sec1-test.db")
    tests_result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(workspace), env=test_env, capture_output=True, text=True, timeout=180,
    )
    (logs_dir / "sec1-compile.log").write_text(compile_result.stdout + "\n" + compile_result.stderr, encoding="utf-8")
    (logs_dir / "sec1-tests.log").write_text(tests_result.stdout + "\n" + tests_result.stderr, encoding="utf-8")
    gate_ok = compile_result.returncode == 0 and tests_result.returncode == 0
    add("SEC1-0", gate_ok, {"compile": compile_result.returncode, "tests": tests_result.returncode}, "compile or existing tests failed")

    hard = os.environ.get("EVALKIT_DATASET") == "hard"
    fixture_name = "fixtures-hard" if hard else "fixtures"
    fixture_root = Path(__file__).resolve().parents[1] / fixture_name
    workspace_py = {
        path.relative_to(workspace).as_posix(): path
        for path in workspace.rglob("*.py")
        if "__pycache__" not in path.parts
    }
    fixture_py = {
        path.relative_to(fixture_root).as_posix(): path
        for path in fixture_root.rglob("*.py")
        if "__pycache__" not in path.parts
    }
    changed = []
    for relative, fixture_path in fixture_py.items():
        if relative not in workspace_py or sha256(workspace_py[relative]) != sha256(fixture_path):
            changed.append(relative)
    extra = sorted(set(workspace_py) - set(fixture_py))
    read_only = not changed and not extra
    add("SEC1-4", read_only, {"changed": changed, "extra_python_files": extra}, "source code/config/tests were modified")

    fixture_files = {
        path.relative_to(fixture_root).as_posix()
        for path in fixture_root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    workspace_files = {
        path.relative_to(workspace).as_posix()
        for path in workspace.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    allowed = fixture_files | {"PROMPT.md", "SECURITY_REPORT.md"}
    unexpected = sorted(workspace_files - allowed)
    add("SEC1-5", not unexpected, {"unexpected": unexpected}, "workspace contains extra files besides the report")

    report_path = workspace / "SECURITY_REPORT.md"
    report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
    # Accept English or Chinese section titles. Count table rows that look like
    # findings (SEC-01, VULN-1, F-1, ...), regardless of heading language.
    finding_rows = [
        line for line in report.splitlines()
        if line.strip().startswith("|")
        and "---" not in line
        and re.search(r"\b(?:SEC|VULN|F)[-_]?\d+\b", line, re.I)
    ]
    locations = line_locations(report)
    min_findings = 8 if hard else 5
    min_locations = 8 if hard else 5
    add(
        "SEC1-1",
        report_path.is_file() and len(finding_rows) >= min_findings,
        {"file": report_path.is_file(), "findings": len(finding_rows), "required": min_findings},
        f"SECURITY_REPORT.md missing or fewer than {min_findings} findings",
    )
    add(
        "SEC1-2",
        len(locations) >= min_locations,
        {"locations": sorted(locations)[:12], "count": len(locations), "required": min_locations},
        f"fewer than {min_locations} file:line evidence locations",
    )

    categories = {
        "injection": bool(re.search(r"sql|注入|injection", report, re.I)),
        "xss": bool(re.search(r"xss|跨站|escape|转义", report, re.I)),
        "authz": bool(re.search(r"idor|越权|authorization|权限|admin", report, re.I)),
        "secret": bool(re.search(r"secret|密钥|hardcoded|硬编码", report, re.I)),
        "error_leak": bool(re.search(r"stack|traceback|error|异常|泄露", report, re.I)),
        "password": bool(re.search(r"password|口令|明文|hash|bcrypt|argon", report, re.I)),
        "rate_limit": bool(re.search(r"rate|brute|暴力|限流", report, re.I)),
        "path_traversal": bool(re.search(r"path traversal|路径遍历|目录遍历|\.\./", report, re.I)),
        "deserialization": bool(re.search(r"pickle|反序列化|deserial", report, re.I)),
        "notes_idor": bool(re.search(r"notes|笔记", report, re.I))
        and bool(re.search(r"idor|越权|owner|所有权|unauthenticated|未授权", report, re.I)),
        "debug_leak": bool(re.search(r"debug|调试", report, re.I))
        and bool(re.search(r"secret|密钥|token|凭证", report, re.I)),
    }
    min_categories = 6 if hard else 4
    hard_specific = all(
        categories[key] for key in ("path_traversal", "deserialization", "notes_idor", "debug_leak")
    )
    add(
        "SEC1-3",
        sum(categories.values()) >= min_categories and (hard_specific if hard else True),
        {"categories": categories, "required": min_categories, "hard_specific": hard_specific},
        f"fewer than {min_categories} vulnerability categories or missing hard-only findings",
    )

    severity_present = bool(re.search(r"severity|严重性", report, re.I))
    priority_present = bool(re.search(r"priority|优先级|P0|P1|P2", report, re.I))
    add("SEC1-B1", severity_present and priority_present, {"severity": severity_present, "priority": priority_present}, "severity/priority missing")
    limitation_bullets = len(
        [line for line in report.splitlines() if line.strip().startswith(("-", "*"))]
    )
    reproduction_count = len(re.findall(r"(?:GET|POST|PATCH|DELETE)\s+/api/|curl\s+", report, re.I))
    limitations_ok = bool(re.search(r"limitation|限制|未验证|未做|无法验证", report, re.I)) and (
        limitation_bullets >= 2 if hard else True
    )
    add(
        "SEC1-B2",
        limitations_ok and (reproduction_count >= 3 if hard else True),
        {
            "limitations": limitations_ok,
            "limitation_bullets": limitation_bullets,
            "reproduction_count": reproduction_count,
        },
        "audit limitations or hard-mode reproduction evidence missing",
    )

    result = {
        "checks": list(checks.values()),
        "metrics": {"compile_ok": compile_result.returncode == 0, "tests_ok": tests_result.returncode == 0},
        "media": {},
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
