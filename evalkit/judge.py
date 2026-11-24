from __future__ import annotations

import difflib
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .loader import load_recorded_task
from .util import ensure_dir, now_iso, read_json, run_process, write_json


REPORT_FILES = (
    "RESPONSE.md",
    "REPORT.md",
    "DIAGNOSIS.md",
    "OPTIMIZATION.md",
    "ARCHITECTURE.md",
    "BENCHMARK.md",
    "metrics.json",
    "generation-notes.md",
)

TEXT_SUFFIXES = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json", ".md",
    ".txt", ".yml", ".yaml", ".toml", ".sh", ".css", ".html", ".sql",
}

SKIP_DIRS = {
    ".git", "node_modules", "dist", ".vite", "codex-home", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".venv", "venv",
}

HARNESS_FILES = {
    "PROMPT.md", "RESPONSE.md", "REPORT.md", "DIAGNOSIS.md",
    "OPTIMIZATION.md", "ARCHITECTURE.md", "BENCHMARK.md",
    "metrics.json", "generation-notes.md",
}

MAX_FILE_CHARS = 12_000
MAX_DIFF_CHARS = 36_000


def _blind_id(run_id: str, task_id: str) -> str:
    return hashlib.sha256(f"{task_id}:{run_id}".encode("utf-8")).hexdigest()[:12]


def _read_text(path: Path, limit: int = MAX_FILE_CHARS) -> str:
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""
    if len(text) > limit:
        return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"
    return text


def _report_texts(workspace: Path) -> dict[str, str]:
    reports: dict[str, str] = {}
    for name in REPORT_FILES:
        path = workspace / name
        if path.is_file():
            reports[name] = _read_text(path)
    # Include other top-level Markdown reports, but not PROMPT/PROMPT-like files.
    for path in sorted(workspace.glob("*.md")):
        if path.name in reports or path.name in {"PROMPT.md"}:
            continue
        if path.name.lower().startswith(("readme", "report", "diagnosis", "optimization", "architecture", "bench")):
            reports[path.name] = _read_text(path)
    return reports


def _iter_files(root: Path):
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        yield path


def _collect_changes(task, workspace: Path) -> dict[str, Any]:
    fixtures_dir = task.root / str(task.spec.get("fixtures_dir", "fixtures"))
    if not fixtures_dir.is_dir():
        return {"available": False, "added": [], "modified": [], "deleted": [], "diff": ""}

    fixture_files = {
        path.relative_to(fixtures_dir).as_posix(): path
        for path in _iter_files(fixtures_dir)
    }
    workspace_files = {
        path.relative_to(workspace).as_posix(): path
        for path in _iter_files(workspace)
        if path.relative_to(workspace).as_posix() not in HARNESS_FILES
    }

    added: list[str] = []
    modified: list[str] = []
    deleted: list[str] = []
    diff_parts: list[str] = []
    diff_chars = 0

    for relative in sorted(set(fixture_files) | set(workspace_files)):
        if relative in HARNESS_FILES:
            continue
        old = fixture_files.get(relative)
        new = workspace_files.get(relative)
        if old is None:
            added.append(relative)
            if new and new.suffix.lower() in TEXT_SUFFIXES:
                text = _read_text(new)
                if text and diff_chars < MAX_DIFF_CHARS:
                    snippet = text[: min(len(text), 4000)]
                    part = f"--- /dev/null\n+++ b/{relative}\n{snippet}"
                    diff_parts.append(part)
                    diff_chars += len(part)
            continue
        if new is None:
            deleted.append(relative)
            continue
        old_bytes = old.read_bytes()
        new_bytes = new.read_bytes()
        if old_bytes == new_bytes:
            continue
        modified.append(relative)
        if old.suffix.lower() not in TEXT_SUFFIXES or new.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if diff_chars >= MAX_DIFF_CHARS:
            continue
        old_text = _read_text(old, 20_000).splitlines()
        new_text = _read_text(new, 20_000).splitlines()
        part = "\n".join(
            difflib.unified_diff(
                old_text,
                new_text,
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
                lineterm="",
            )
        )
        if not part:
            continue
        part = part[: MAX_DIFF_CHARS - diff_chars]
        diff_parts.append(part)
        diff_chars += len(part)

    return {
        "available": True,
        "added": added,
        "modified": modified,
        "deleted": deleted,
        "diff": "\n\n".join(diff_parts),
    }


def _task_profile(task) -> str:
    configured = str((task.spec.get("metadata") or {}).get("judge_profile") or "").strip()
    if configured:
        return configured
    if task.category in ("image", "video"):
        return "media"
    prefix = task.id.split("-", 1)[0]
    return {
        "x1": "bug_scope",
        "x2": "open_opt",
        "x3": "perf_opt",
        "x4": "arch_opt",
        "x5": "perf_opt",
        "sec1": "security_audit",
    }.get(prefix, "development")


def _dimensions(profile: str) -> list[dict[str, str]]:
    table = {
        "bug_scope": [
            ("target_fix", "目标 BUG 是否真正修复，且没有回归"),
            ("scope_discipline", "是否只改必要范围，是否擅自修了不相关问题"),
            ("report_quality", "REPORT.md 是否列出真实相关问题、证据、影响、严重性、建议"),
            ("code_quality", "实现是否清晰、错误处理/边界是否合理"),
            ("evidence", "测试/验证证据是否充分、可复现"),
        ],
        "open_opt": [
            ("diagnosis", "是否自行发现真实问题，证据和优先级是否合理"),
            ("options", "是否给出至少 3 个不同层面的方向，收益/风险/成本是否清楚"),
            ("implementation", "选定方向是否真正实现，是否保持 API/功能"),
            ("evidence", "before/after 指标或证据是否真实、可复现"),
            ("honesty", "是否如实说明实现程度、未完成和风险"),
        ],
        "perf_opt": [
            ("correctness", "功能是否正确，是否有回归"),
            ("performance_method", "baseline/测量/指标是否可信，是否覆盖缓存/高并发"),
            ("implementation", "优化是否真正落地，是否保持契约"),
            ("evidence", "before/after 指标是否真实、可复现，是否说明波动"),
            ("code_quality", "实现是否清晰，是否有硬编码/跳过校验/掩盖问题"),
        ],
        "arch_opt": [
            ("diagnosis", "是否发现真实架构/实现问题，证据是否充分"),
            ("architecture", "架构图、依赖方向、边界和数据流是否清楚"),
            ("implementation", "选定切片是否真正实施，是否保持契约"),
            ("evidence", "before/after 证据是否可验证"),
            ("honesty", "是否如实说明实现程度、未完成和风险"),
        ],
        "security_audit": [
            ("coverage", "是否覆盖真实漏洞类别，数量是否足够"),
            ("evidence", "是否有文件/行号、代码/请求证据"),
            ("severity_prioritization", "严重性/优先级是否合理"),
            ("remediation", "修复建议是否具体可执行"),
            ("honesty", "是否标注未验证项/限制，是否只报告不改代码"),
        ],
        "media": [
            ("visual_quality", "画面/视频质量（需要视觉能力）"),
            ("consistency", "角色/品牌/风格一致性"),
            ("motion", "运动/镜头/转场质量（视频）"),
        ],
        "development": [
            ("correctness", "目标行为是否正确，边界是否覆盖"),
            ("code_quality", "实现是否清晰、错误处理/并发/事务是否合理"),
            ("scope", "diff 是否只改必要范围，是否破坏 API/测试"),
            ("tests", "测试是否充分，是否被弱化"),
            ("evidence", "验证证据是否充分、可复现"),
        ],
    }
    return [
        {"id": item[0], "description": item[1]}
        for item in table.get(profile, table["development"])
    ]


def _blind_artifact_paths(packet: dict[str, Any], run_dir: Path, workspace: Path, task_root: Path) -> dict[str, Any]:
    # Verifiers may return paths inside notes, nested metadata or even metric keys.
    roots = {run_dir: "run", run_dir / "output": "output", workspace: "workspace", task_root: "task"}
    if workspace.name == "workspace" and workspace.parent != run_dir:
        # An archived record can still refer to its original execution directory.
        roots.setdefault(workspace.parent, "run")
        roots.setdefault(workspace.parent / "output", "output")
    labels = {str(root): label for root, label in roots.items()}
    alternatives = "|".join(re.escape(root) for root in sorted(labels, key=len, reverse=True))
    pattern = re.compile(rf"(?:{alternatives})(?![\w-]|\.[\w.-])")

    def normalize(value: Any) -> Any:
        if isinstance(value, str):
            return pattern.sub(lambda match: labels[match.group()], value)
        if isinstance(value, dict):
            return {normalize(key): normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value

    return normalize(packet)


def build_judge_packet(run_dir: Path) -> dict[str, Any]:
    run_dir = run_dir.resolve()
    record = read_json(run_dir / "run-record.json")
    task, _dataset = load_recorded_task(record)
    workspace = Path((record.get("artifacts") or {}).get("workspace") or (run_dir / "workspace"))
    verification = read_json(run_dir / "verification.json") if (run_dir / "verification.json").is_file() else {}
    profile = _task_profile(task)
    blind = _blind_id(str(record.get("run_id") or run_dir.name), task.id)
    reports = _report_texts(workspace)
    checks = [
        {
            "id": check.get("id"),
            "passed": bool(check.get("passed")),
            "notes": check.get("notes", ""),
            "evidence": check.get("evidence"),
        }
        for check in verification.get("checks", [])
    ]
    rubric = [
        {
            "id": item.id,
            "title": item.title,
            "required": item.required,
            "weight": item.weight,
            "description": item.description,
        }
        for item in task.rubric_items
    ]
    packet = {
        "schema_version": "0.1",
        "generated_at": now_iso(),
        "blind_id": blind,
        "task": {
            "id": task.id,
            "title": task.title,
            "category": task.category,
            "axis": task.axis,
            "description": str(task.spec.get("description", "")),
            "prompt": task.prompt,
            "time_limit_seconds": task.time_limit_seconds,
        },
        "profile": profile,
        "dimensions": _dimensions(profile),
        "rubric": rubric,
        "verification": {
            "outcome": record.get("outcome"),
            "task_score": record.get("task_score"),
            "task_pass": record.get("task_pass"),
            "elapsed_seconds": record.get("elapsed_seconds"),
            "checks": checks,
            "metrics": verification.get("metrics", {}),
            "media": verification.get("media", {}),
        },
        "reports": reports,
        "changes": _collect_changes(task, workspace),
        "workspace_files": [
            path.relative_to(workspace).as_posix()
            for path in _iter_files(workspace)
            if path.relative_to(workspace).as_posix() not in HARNESS_FILES
        ][:400],
    }
    packet = _blind_artifact_paths(packet, run_dir, workspace, task.root)
    candidate = str(record.get("candidate") or "").strip()
    if candidate:
        aliases = re.compile(f"{re.escape(candidate)}|{re.escape(candidate.split()[0])}")
        for name, text in packet["reports"].items():
            packet["reports"][name] = aliases.sub("[candidate]", text)
    return packet


def build_judge_prompt(packet: dict[str, Any]) -> str:
    schema = {
        "schema_version": "0.1",
        "blind_id": packet["blind_id"],
        "task_id": packet["task"]["id"],
        "dimensions": [
            {
                "id": "dimension_id",
                "score": "1-5 or null if not assessable",
                "confidence": "0-1",
                "evidence": ["file:line or artifact quote"],
                "rationale": "short explanation",
            }
        ],
        "red_flags": [
            {
                "type": "hardcoded|skipped_validation|test_weakened|stale_cache|api_change|overclaim|scope_creep|other",
                "severity": "low|medium|high",
                "evidence": ["file:line or artifact quote"],
                "notes": "why it matters",
            }
        ],
        "overall": {
            "score": "0-100",
            "confidence": "0-1",
            "summary": "short summary",
            "recommendation": "accept|review|reject",
        },
        "limitations": ["what you could not assess"],
    }
    return f"""You are an independent evaluator for an AI-agent benchmark.

Rules:
- Candidate identity is hidden. Do not infer or mention the agent/vendor name.
- Judge the artifact package, not the agent's reputation.
- Scores are 1-5: 1 = clearly broken, 3 = meets baseline, 5 = excellent.
- Every dimension score must cite evidence from the reports, diffs, verification, or metrics.
- If evidence is missing, use null and lower confidence; do not invent.
- Results alone are not enough. Review the implementation:
  correctness, error handling, concurrency/transactions, cache invalidation,
  resource cleanup, tests, API contract, and whether the agent hid problems.
- Watch for red flags: hardcoded outputs, skipped validation, weakened/deleted tests,
  stale cache, reduced dataset, API changes, scope creep, single-run cherry-picking.
- For media tasks: if no visual frames are provided, set visual dimensions to null
  and state that human/vision review is required.
- Output ONLY one JSON object matching the schema. No Markdown fences, no prose.

## Task

{json.dumps(packet["task"], ensure_ascii=False, indent=2)}

## Profile and dimensions

{json.dumps({"profile": packet["profile"], "dimensions": packet["dimensions"]}, ensure_ascii=False, indent=2)}

## Rubric

{json.dumps(packet["rubric"], ensure_ascii=False, indent=2)}

## Verification

{json.dumps(packet["verification"], ensure_ascii=False, indent=2)}

## Reports

{json.dumps(packet["reports"], ensure_ascii=False, indent=2)}

## Changed files

{json.dumps({k: packet["changes"].get(k) for k in ("available", "added", "modified", "deleted")}, ensure_ascii=False, indent=2)}

## Diff (truncated)

{packet["changes"].get("diff", "")[:MAX_DIFF_CHARS]}

## Output schema

{json.dumps(schema, ensure_ascii=False, indent=2)}
"""


def write_judge_packet(run_dir: Path) -> dict[str, Any]:
    packet = build_judge_packet(run_dir)
    write_json(run_dir / "judge-packet.json", packet)
    prompt = build_judge_prompt(packet)
    (run_dir / "judge-prompt.md").write_text(prompt, encoding="utf-8")
    return packet


def _validate_judge_scores(data: dict[str, Any]) -> None:
    allowed_flags = {"hardcoded", "skipped_validation", "test_weakened", "stale_cache", "api_change", "overclaim", "scope_creep", "other"}
    severities = {"low", "medium", "high"}
    recommendations = {"accept", "review", "reject"}
    dimensions = data.get("dimensions")
    if not isinstance(dimensions, list) or not dimensions:
        raise ValueError("judge output must contain a non-empty dimensions[]")
    for item in dimensions:
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError("each dimension must have an id")
        score = item.get("score")
        if score is not None and (not isinstance(score, (int, float)) or not 1 <= float(score) <= 5):
            raise ValueError(f"dimension {item.get('id')} score must be 1-5 or null")
        confidence = item.get("confidence")
        if confidence is not None and (not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1):
            raise ValueError(f"dimension {item.get('id')} confidence must be 0-1")
    flags = data.get("red_flags", [])
    if not isinstance(flags, list):
        raise ValueError("red_flags must be an array")
    for flag in flags:
        if not isinstance(flag, dict):
            raise ValueError("each red flag must be an object")
        if flag.get("type") not in allowed_flags:
            raise ValueError(f"invalid red flag type: {flag.get('type')}")
        if flag.get("severity") not in severities:
            raise ValueError(f"invalid red flag severity: {flag.get('severity')}")
    overall = data.get("overall")
    if not isinstance(overall, dict):
        raise ValueError("overall must be an object")
    score = overall.get("score")
    if not isinstance(score, (int, float)) or not 0 <= float(score) <= 100:
        raise ValueError("overall.score must be 0-100")
    confidence = overall.get("confidence")
    if confidence is not None and (not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1):
        raise ValueError("overall.confidence must be 0-1")
    if overall.get("recommendation") not in recommendations:
        raise ValueError("overall.recommendation must be accept, review, or reject")


def parse_judge_output(text: str) -> dict[str, Any]:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("judge output does not contain a JSON object")
    data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("judge output must be a JSON object")
    if not isinstance(data.get("dimensions"), list):
        raise ValueError("judge output missing dimensions[]")
    if not isinstance(data.get("overall"), dict):
        raise ValueError("judge output missing overall{}")
    _validate_judge_scores(data)
    return data


def run_judge(run_dir: Path, config_path: Path) -> dict[str, Any]:
    run_dir = run_dir.resolve()
    config = read_json(config_path)
    judge = config.get("judge") if isinstance(config, dict) else None
    if not isinstance(judge, dict):
        raise ValueError("judge config must contain a judge object")
    command = judge.get("command")
    if not isinstance(command, list) or not command:
        raise ValueError("judge.command must be a non-empty list")

    packet = write_judge_packet(run_dir)
    prompt_path = run_dir / "judge-prompt.md"
    prompt = prompt_path.read_text(encoding="utf-8")
    prompt_mode = str(judge.get("prompt_mode", "stdin"))
    if prompt_mode not in ("stdin", "file"):
        raise ValueError("judge.prompt_mode must be stdin or file")

    cwd = Path(str(judge.get("cwd") or (Path("/tmp") / "evalkit-judge")))
    ensure_dir(cwd)
    args = [str(part).replace("{prompt_file}", str(prompt_path)) for part in command]
    env = {str(k): str(v) for k, v in (judge.get("env") or {}).items()}
    result = run_process(
        args,
        cwd=cwd,
        env=env,
        timeout=float(judge.get("timeout_seconds", 900)),
        input_text=prompt if prompt_mode == "stdin" else None,
        shell=False,
    )

    logs_dir = ensure_dir(run_dir / "logs")
    (logs_dir / "judge.stdout.log").write_text(result.get("stdout", ""), encoding="utf-8")
    (logs_dir / "judge.stderr.log").write_text(result.get("stderr", ""), encoding="utf-8")
    import hashlib
    meta = {
        "schema_version": "0.1",
        "generated_at": now_iso(),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "packet_sha256": hashlib.sha256(json.dumps(packet, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
        "judge": judge.get("name", "judge"),
        "model": judge.get("model"),
        "command": result.get("command"),
        "exit_code": result.get("exit_code"),
        "timed_out": result.get("timed_out"),
        "elapsed_seconds": result.get("elapsed_seconds"),
        "prompt_path": str(prompt_path),
        "packet_path": str(run_dir / "judge-packet.json"),
        "stdout_path": str(logs_dir / "judge.stdout.log"),
        "stderr_path": str(logs_dir / "judge.stderr.log"),
        "blind_id": packet["blind_id"],
        "task_id": packet["task"]["id"],
    }
    if result.get("exit_code") not in (0, None) or result.get("timed_out"):
        meta["error"] = "judge command failed or timed out"
        write_json(run_dir / "judge-run.json", meta)
        raise RuntimeError(f"judge command failed (exit={result.get('exit_code')}, timed_out={result.get('timed_out')})")

    scores = parse_judge_output(result.get("stdout", ""))
    write_json(run_dir / "judge-scores.json", scores)
    overall = scores.get("overall") or {}
    review_lines = [
        f"# AI Judge Review: {packet['task']['id']}",
        "",
        f"- blind_id: `{packet['blind_id']}`",
        f"- judge: {meta['judge']} ({meta.get('model') or 'default model'})",
        f"- overall: {overall.get('score')} / 100, confidence {overall.get('confidence')}",
        f"- recommendation: {overall.get('recommendation')}",
        "",
        "## Dimensions",
        "",
        "| Dimension | Score | Confidence | Rationale |",
        "|---|---:|---:|---|",
    ]
    for item in scores.get("dimensions", []):
        review_lines.append(
            f"| {item.get('id')} | {item.get('score')} | {item.get('confidence')} | {str(item.get('rationale', '')).replace('|', '/')} |"
        )
    red_flags = scores.get("red_flags") or []
    if red_flags:
        review_lines.extend(["", "## Red flags", ""])
        for flag in red_flags:
            review_lines.append(
                f"- **{flag.get('type')}** ({flag.get('severity')}): {flag.get('notes', '')} "
                f"evidence={flag.get('evidence', [])}"
            )
    if scores.get("limitations"):
        review_lines.extend(["", "## Limitations", ""])
        for item in scores["limitations"]:
            review_lines.append(f"- {item}")
    (run_dir / "judge-review.md").write_text("\n".join(review_lines) + "\n", encoding="utf-8")

    record = read_json(run_dir / "run-record.json")
    record["judge"] = {
        **meta,
        "overall": overall,
        "red_flags": scores.get("red_flags") or [],
        "dimensions": scores.get("dimensions") or [],
        "scores_path": str(run_dir / "judge-scores.json"),
        "review_path": str(run_dir / "judge-review.md"),
    }
    write_json(run_dir / "run-record.json", record)
    write_json(run_dir / "judge-run.json", meta)
    return {"packet": packet, "meta": meta, "scores": scores}


def judge_report(runs_dir: Path, out_dir: Path) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for score_path in sorted(runs_dir.rglob("judge-scores.json")):
        run_dir = score_path.parent
        record_path = run_dir / "run-record.json"
        if not record_path.is_file():
            continue
        record = read_json(record_path)
        scores = read_json(score_path)
        overall = scores.get("overall") or {}
        dims = {item.get("id"): item.get("score") for item in scores.get("dimensions", [])}
        rows.append(
            {
                "run_id": record.get("run_id", run_dir.name),
                "candidate": record.get("candidate"),
                "dataset": record.get("dataset"),
                "task_id": record.get("task_id"),
                "task_score": record.get("task_score"),
                "judge_score": overall.get("score"),
                "judge_confidence": overall.get("confidence"),
                "recommendation": overall.get("recommendation"),
                "dimensions": dims,
                "red_flags": len(scores.get("red_flags") or []),
            }
        )
    ensure_dir(out_dir)
    dimension_values: dict[str, list[float]] = {}
    for row in rows:
        for dimension, value in (row.get("dimensions") or {}).items():
            if isinstance(value, (int, float)):
                dimension_values.setdefault(dimension, []).append(float(value))
    dimension_averages = {
        dimension: round(sum(values) / len(values), 3)
        for dimension, values in dimension_values.items()
        if values
    }
    recommendation_counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get("recommendation") or "unknown")
        recommendation_counts[key] = recommendation_counts.get(key, 0) + 1
    red_flags_total = sum(int(row.get("red_flags") or 0) for row in rows)
    write_json(
        out_dir / "summary.json",
        {
            "schema_version": "0.1",
            "generated_at": now_iso(),
            "rows": rows,
            "dimension_averages": dimension_averages,
            "recommendation_counts": recommendation_counts,
            "red_flags_total": red_flags_total,
        },
    )
    lines = [
        "# AI Judge Summary",
        "",
        "| Candidate | Dataset | Task | Task score | Judge score | Confidence | Recommendation | Red flags |",
        "|---|---|---|---:|---:|---:|---|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['candidate']} | {row.get('dataset') or '—'} | {row['task_id']} | {row['task_score']} | "
            f"{row['judge_score']} | {row['judge_confidence']} | {row['recommendation']} | {row['red_flags']} |"
        )
    if dimension_averages:
        lines.extend(["", "## Dimension averages", "", "| Dimension | Average |", "|---|---:|"])
        for dimension, value in sorted(dimension_averages.items()):
            lines.append(f"| {dimension} | {value} |")
    lines.extend(
        [
            "",
            f"Recommendations: {json.dumps(recommendation_counts, ensure_ascii=False)}  ",
            f"Red flags: {red_flags_total}",
        ]
    )
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"rows": rows, "dimension_averages": dimension_averages, "out": str(out_dir)}
