from __future__ import annotations

from pathlib import Path
from typing import Any

from .loader import apply_dataset, load_task
from .util import ensure_dir, now_iso, read_json, write_json

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "configs" / "dimensions.json"
INVALID_OUTCOMES = {
    "service_error",
    "invalid_evaluator",
    "access_blocked",
    "unsupported_configuration",
    "timeout",
    "awaiting_review",
}


def load_catalog(path: Path | None = None) -> dict[str, Any]:
    data = read_json(path or DEFAULT_CATALOG)
    if not isinstance(data, dict):
        raise ValueError("dimensions catalog must be a JSON object")
    if not isinstance(data.get("dimensions"), dict):
        raise ValueError("dimensions catalog must contain dimensions{}")
    if not isinstance(data.get("profiles"), dict):
        raise ValueError("dimensions catalog must contain profiles{}")
    return data


def _profile(record: dict[str, Any], task_spec: dict[str, Any] | None = None) -> str:
    metadata = (task_spec or {}).get("metadata") or {}
    configured = str(metadata.get("judge_profile") or "").strip()
    if configured:
        return configured
    category = str(record.get("category") or "")
    if category in ("image", "video"):
        return "media"
    prefix = str(record.get("task_id") or "").split("-", 1)[0]
    return {
        "x1": "bug_scope",
        "x2": "open_opt",
        "x3": "perf_opt",
        "x4": "arch_opt",
        "x5": "perf_opt",
        "sec1": "security_audit",
    }.get(prefix, "development")


def _task_spec(record: dict[str, Any]) -> dict[str, Any] | None:
    task_path = (record.get("artifacts") or {}).get("task_pack")
    if not task_path:
        return None
    try:
        task = load_task(Path(task_path))
        task, _dataset = apply_dataset(task, record.get("dataset"))
        return task.spec
    except Exception:  # noqa: BLE001 - scorecard should still render hard metrics
        return None


def _judge_scores(run_dir: Path, record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    path = run_dir / "judge-scores.json"
    if path.is_file():
        data = read_json(path)
        if isinstance(data, dict):
            return data, data.get("overall") if isinstance(data.get("overall"), dict) else None
    judge = record.get("judge") if isinstance(record.get("judge"), dict) else {}
    dimensions = judge.get("dimensions")
    overall = judge.get("overall") if isinstance(judge.get("overall"), dict) else None
    if isinstance(dimensions, list):
        return {"dimensions": dimensions, "red_flags": judge.get("red_flags") or []}, overall
    return {}, overall


def _normalise_judge_dimensions(scores: dict[str, Any], aliases: dict[str, str]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in scores.get("dimensions") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        dim_id = aliases.get(str(item["id"]), str(item["id"]))
        result[dim_id] = item
    return result


def _human_dimensions(path: Path | None) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    if path is None or not path.is_file():
        return {}, {}
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("human review must be a JSON object")
    result: dict[str, dict[str, Any]] = {}
    raw = data.get("dimensions")
    if isinstance(raw, dict):
        for dim_id, value in raw.items():
            if isinstance(value, dict):
                result[str(dim_id)] = value
            elif isinstance(value, (int, float)):
                result[str(dim_id)] = {"score": float(value)}
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("id"):
                result[str(item["id"])] = item
    return result, data


def _quality_index(
    dimensions: list[dict[str, Any]],
    catalog: dict[str, Any],
) -> tuple[float | None, str]:
    weights = {
        str(key): float(value.get("weight", 1))
        for key, value in (catalog.get("dimensions") or {}).items()
        if isinstance(value, dict)
    }
    scored = [item for item in dimensions if isinstance(item.get("score"), (int, float))]
    if not scored:
        return None, "none"
    total_weight = sum(weights.get(item["id"], 1.0) for item in scored)
    if total_weight <= 0:
        return None, "none"
    weighted = sum(float(item["score"]) * weights.get(item["id"], 1.0) for item in scored)
    sources = {item.get("source") for item in scored}
    if sources == {"human"}:
        source = "human"
    elif "human" in sources:
        source = "mixed"
    else:
        source = "ai"
    return round(weighted / total_weight / 5 * 100, 1), source


def build_scorecard(
    run_dir: Path,
    *,
    human_path: Path | None = None,
    catalog_path: Path | None = None,
) -> dict[str, Any]:
    run_dir = run_dir.resolve()
    record = read_json(run_dir / "run-record.json")
    catalog = load_catalog(catalog_path)
    task_spec = _task_spec(record)
    profile = _profile(record, task_spec)

    acceptance = [item for item in (record.get("acceptance") or []) if isinstance(item, dict)]
    required = [item for item in acceptance if item.get("required")]
    required_passed = sum(1 for item in required if item.get("passed"))
    checks_passed = sum(1 for item in acceptance if item.get("passed"))
    critical_failures = [str(item.get("id")) for item in required if not item.get("passed")]
    media = record.get("media") if isinstance(record.get("media"), dict) else {}
    outcome = str(record.get("outcome") or "unknown")
    gate_ok = outcome not in INVALID_OUTCOMES and required_passed == len(required)
    task_pass = record.get("task_pass")
    hard_pass = bool(gate_ok and task_pass is not False)
    fully_passed = bool(
        task_pass is True
        or (record.get("scored_only") and (record.get("task_score") or 0) >= 100)
    )
    if outcome in INVALID_OUTCOMES:
        status = "invalid"
    elif not gate_ok:
        status = "fail"
    elif fully_passed:
        status = "pass"
    else:
        status = "partial"

    scores, overall = _judge_scores(run_dir, record)
    judge_map = _normalise_judge_dimensions(scores, catalog.get("aliases") or {})
    human_path = human_path or (run_dir / "human-review.json")
    human_map, human_data = _human_dimensions(human_path)

    dimensions: list[dict[str, Any]] = []
    for dim_id in catalog.get("profiles", {}).get(profile, catalog["profiles"]["development"]):
        meta = (catalog.get("dimensions") or {}).get(dim_id) or {}
        judge_item = judge_map.get(dim_id)
        human_item = human_map.get(dim_id)
        if human_item and isinstance(human_item.get("score"), (int, float)):
            source = "human"
            item = human_item
        elif judge_item and isinstance(judge_item.get("score"), (int, float)):
            source = "ai"
            item = judge_item
        else:
            source = "missing"
            item = {}
        dimensions.append(
            {
                "id": dim_id,
                "title": meta.get("title", dim_id),
                "description": meta.get("description", ""),
                "score": item.get("score"),
                "scale": "1-5",
                "source": source,
                "confidence": item.get("confidence"),
                "rationale": item.get("rationale") or item.get("notes"),
                "human_optional": True,
            }
        )

    # Optional human dimensions that are not in the AI profile (e.g. honesty).
    seen = {item["id"] for item in dimensions}
    for dim_id, item in human_map.items():
        if dim_id in seen or not isinstance(item.get("score"), (int, float)):
            continue
        meta = (catalog.get("dimensions") or {}).get(dim_id) or {}
        dimensions.append(
            {
                "id": dim_id,
                "title": meta.get("title", dim_id),
                "description": meta.get("description", ""),
                "score": item.get("score"),
                "scale": "1-5",
                "source": "human",
                "confidence": item.get("confidence"),
                "rationale": item.get("rationale") or item.get("notes"),
                "human_optional": True,
            }
        )

    quality_index, quality_source = _quality_index(dimensions, catalog)
    recommendation = (overall or {}).get("recommendation")
    if not recommendation:
        recommendation = "accept" if status == "pass" else ("review" if status == "partial" else "reject")

    return {
        "schema_version": "0.1",
        "generated_at": now_iso(),
        "run_id": record.get("run_id"),
        "candidate": record.get("candidate"),
        "task_id": record.get("task_id"),
        "task_title": record.get("task_title"),
        "dataset": record.get("dataset"),
        "profile": profile,
        "status": status,
        "recommendation": recommendation,
        "hard": {
            "outcome": outcome,
            "task_score": record.get("task_score"),
            "task_pass": task_pass,
            "fully_passed": fully_passed,
            "gate_ok": gate_ok,
            "required_checks_passed": required_passed,
            "required_checks_total": len(required),
            "checks_passed": checks_passed,
            "checks_total": len(acceptance),
            "critical_failures": critical_failures,
            "elapsed_seconds": record.get("elapsed_seconds"),
            "media_hard_pass": media.get("hard_pass"),
            "media_quality": media.get("quality"),
            "task_metrics": record.get("task_metrics") or {},
        },
        "dimensions": dimensions,
        "quality_index": quality_index,
        "quality_source": quality_source,
        "judge": {
            "present": bool(scores),
            "overall": overall,
            "confidence": (overall or {}).get("confidence"),
            "red_flags": scores.get("red_flags") or [],
        },
        "human_review": {
            "present": bool(human_map),
            "reviewer": human_data.get("reviewer"),
            "notes": human_data.get("notes"),
            "optional": True,
        },
        "notes": [
            "hard.* 是自动验收结果，不由 AI/human 覆盖。",
            "dimensions 默认由 AI judge 填充；human review 可按维度覆盖或确认。",
            "quality_index 是 1-5 维度加权换算的 0-100 参考值，不改变自动通过/档位。",
        ],
    }


def render_markdown(scorecard: dict[str, Any]) -> str:
    hard = scorecard.get("hard") or {}
    lines = [
        f"# Scorecard: {scorecard.get('task_id')} / {scorecard.get('candidate')}",
        "",
        f"- dataset: `{scorecard.get('dataset') or 'base'}`",
        f"- profile: `{scorecard.get('profile')}`",
        f"- status: `{scorecard.get('status')}`",
        f"- recommendation: `{scorecard.get('recommendation')}`",
        f"- quality index: {scorecard.get('quality_index') if scorecard.get('quality_index') is not None else '—'} ({scorecard.get('quality_source')})",
        "",
        "## 硬性指标（自动，不可被 AI/human 覆盖）",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| outcome | {hard.get('outcome')} |",
        f"| task_score | {hard.get('task_score')} |",
        f"| task_pass | {hard.get('task_pass')} |",
        f"| gate_ok | {hard.get('gate_ok')} |",
        f"| required checks | {hard.get('required_checks_passed')}/{hard.get('required_checks_total')} |",
        f"| all checks | {hard.get('checks_passed')}/{hard.get('checks_total')} |",
        f"| critical failures | {', '.join(hard.get('critical_failures') or []) or '—'} |",
        f"| elapsed_seconds | {hard.get('elapsed_seconds')} |",
        f"| media_hard_pass | {hard.get('media_hard_pass')} |",
        "",
        "## 维度（AI 优先，human 可选）",
        "",
        "| 维度 | 分数(1-5) | 来源 | 置信度 | 说明 |",
        "|---|---:|---|---:|---|",
    ]
    for item in scorecard.get("dimensions") or []:
        rationale = str(item.get("rationale") or "").replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {item.get('title')} (`{item.get('id')}`) | {item.get('score') if item.get('score') is not None else '—'} | "
            f"{item.get('source')} | {item.get('confidence') if item.get('confidence') is not None else '—'} | {rationale} |"
        )
    lines.extend(
        [
            "",
            "> 人工评分是可选项；未提供 human-review.json 时，维度来源为 AI。",
            "> AI/human 维度分不改变硬性通过、自动分和 T1–T5 档位。",
            "",
        ]
    )
    if scorecard.get("judge", {}).get("red_flags"):
        lines.append("## Judge red flags")
        lines.append("")
        for flag in scorecard["judge"]["red_flags"]:
            if isinstance(flag, dict):
                lines.append(f"- **{flag.get('type')}** ({flag.get('severity')}): {flag.get('notes', '')}")
            else:
                lines.append(f"- {flag}")
        lines.append("")
    return "\n".join(lines)


def write_scorecard(
    run_dir: Path,
    *,
    human_path: Path | None = None,
    out_dir: Path | None = None,
    catalog_path: Path | None = None,
) -> dict[str, Any]:
    scorecard = build_scorecard(run_dir, human_path=human_path, catalog_path=catalog_path)
    target = ensure_dir(out_dir or run_dir)
    write_json(target / "scorecard.json", scorecard)
    (target / "scorecard.md").write_text(render_markdown(scorecard), encoding="utf-8")
    return scorecard
