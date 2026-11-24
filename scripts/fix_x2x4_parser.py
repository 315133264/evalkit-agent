#!/usr/bin/env python3
"""Apply the X2/X4 report-parser and structural-detection fixes.

Run only when no root-hide agent call is active (tasks/ must be readable/writable).
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors: list[str] = []


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    text = path.read_text(encoding="utf-8")
    if new in text:
        print(f"skip (already applied): {label}")
        return
    if old not in text:
        errors.append(f"pattern missing: {label} ({path})")
        return
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"applied: {label}")


def insert_helper(path: Path, marker: str, helper: str, label: str) -> None:
    text = path.read_text(encoding="utf-8")
    if "def structured_entries" in text:
        print(f"skip (already applied): {label}")
        return
    if marker not in text:
        errors.append(f"marker missing: {label} ({path})")
        return
    path.write_text(text.replace(marker, helper + marker, 1), encoding="utf-8")
    print(f"applied: {label}")


HELPER = '''def structured_entries(text: str, id_pattern: str) -> int:
    """Count issue/direction entries in IDs, numbered headings, or table rows."""
    by_id = id_entries(text, id_pattern)
    numbered_headings = 0
    numbered_bullets = 0
    table_numbered = 0
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"^#{2,6}\\s*\\d+[.、)]\\s+", stripped):
            numbered_headings += 1
        elif re.match(r"^[-*+]\\s*\\d+[.、)]\\s+", stripped):
            numbered_bullets += 1
        elif stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if cells and re.match(r"^\\d+[.、)]?\\b", cells[0]):
                table_numbered += 1
    return max(by_id, numbered_headings, numbered_bullets, table_numbered)


'''

# X2
x2 = ROOT / "tasks/industry/x2-open-opt/verify/verify.py"
insert_helper(x2, "def table_rows(text: str, start: str | None = None) -> list[str]:", HELPER, "X2 structured_entries")
replace_once(
    x2,
    'issue_count = id_entries(diagnosis, r"([API]\\d*[-_]\\d+|[API]\\d+(?![-_]))")',
    'issue_count = structured_entries(diagnosis, r"([API]\\d*[-_]\\d+|[API]\\d+(?![-_]))")',
    "X2 diagnosis count",
)
replace_once(
    x2,
    '''        direction_ids = id_entries(optimization, r"(D\\d+)")
        direction_count = max(len(direction_rows), direction_ids)''',
    '''        direction_ids = id_entries(optimization, r"(D\\d+)")
        status_rows = [
            line for line in table_rows(optimization)
            if re.search(r"已实施|未实施|待办|完成度|人日|估算|是|否", line)
            and not re.match(r"^\\|\\s*[-:]+", line.strip())
        ]
        direction_count = max(len(direction_rows), direction_ids, len(status_rows))''',
    "X2 direction count",
)
replace_once(
    x2,
    '''        evidence = bool(re.search(r"before|after|之前|之后|通过", optimization, re.I)) and bool(re.search(r"实现程度|未完成|未解决|degree|unresolved", optimization, re.I))''',
    '''        evidence = bool(re.search(r"before|after|之前|之后|通过", optimization, re.I)) and bool(
            re.search(r"实现程度|未完成|未解决|未实施|待办|完成度|剩余风险|degree|unresolved", optimization, re.I)
        )''',
    "X2 evidence keywords",
)

# X4
x4 = ROOT / "tasks/industry/x4-arch-opt/verify/verify.py"
insert_helper(x4, "def table_rows(text: str, start: str | None = None) -> list[str]:", HELPER, "X4 structured_entries")
replace_once(
    x4,
    'issue_count = id_entries(architecture, r"([API]\\d*[-_]\\d+|[API]\\d+(?![-_]))")',
    'issue_count = structured_entries(architecture, r"([API]\\d*[-_]\\d+|[API]\\d+(?![-_]))")',
    "X4 issue count",
)
replace_once(
    x4,
    '''        option_ids = id_entries(architecture, r"(D\\d+)")
        option_count = max(len(option_rows), option_ids)''',
    '''        option_ids = id_entries(architecture, r"(D\\d+)")
        option_status_rows = [
            line for line in table_rows(architecture)
            if re.search(r"已实施|未实施|待办|完成度|人日|估算|是|否", line)
            and not re.match(r"^\\|\\s*[-:]+", line.strip())
        ]
        option_count = max(len(option_rows), option_ids, len(option_status_rows))''',
    "X4 option count",
)
replace_once(
    x4,
    '''        service_files = [
            path for path in (workspace / "service.py", workspace / "domain.py")
            if non_empty_lines(path) >= 30
        ]
        for package_name in ("service", "domain"):
            package = workspace / package_name
            if package.is_dir():
                package_lines = sum(non_empty_lines(path) for path in package.rglob("*.py"))
                if package_lines >= 30:
                    service_files.append(package / "__init__.py")''',
    '''        service_files = [
            path for path in (workspace / "service.py", workspace / "domain.py")
            if non_empty_lines(path) >= 30
        ]
        for path in workspace.glob("*.py"):
            name = path.name.lower()
            if (("service" in name or "repository" in name or "repo" in name)
                    and non_empty_lines(path) >= 30):
                service_files.append(path)
        for package_name in ("service", "domain", "repo"):
            package = workspace / package_name
            if package.is_dir():
                package_lines = sum(non_empty_lines(path) for path in package.rglob("*.py"))
                if package_lines >= 30:
                    service_files.append(package / "__init__.py")''',
    "X4 service module detection",
)
replace_once(
    x4,
    '''        evidence = bool(re.search(r"before|after|之前|之后|通过", architecture, re.I)) and bool(
            re.search(r"实现程度|未完成|未解决|未实施|未做|暂不|not implemented|degree", architecture, re.I)
        )''',
    '''        evidence = bool(re.search(r"before|after|之前|之后|通过", architecture, re.I)) and bool(
            re.search(r"实现程度|未完成|未解决|未实施|未做|待办|完成度|剩余风险|暂不|not implemented|degree", architecture, re.I)
        )''',
    "X4 evidence keywords",
)

if errors:
    print("\n".join(errors))
    raise SystemExit(1)
print("X2/X4 parser fixes applied")
