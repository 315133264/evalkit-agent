from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from .models import RubricItem, TaskPack


class ScoringError(Exception):
    pass


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def _manual_value(manual_scores: dict[str, Any] | None, item_id: str) -> Any:
    if not manual_scores:
        return None
    if item_id in manual_scores:
        return manual_scores[item_id]
    checks = manual_scores.get("checks")
    if isinstance(checks, dict):
        return checks.get(item_id)
    return None


def _passed_from_manual(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, dict):
        if "passed" in value:
            return bool(value["passed"])
        if "score" in value:
            return bool(value["score"])
    return bool(value)


def _load_custom_scorer(task: TaskPack):
    raw_path = task.scoring.get("custom_scorer")
    if not raw_path:
        raise ScoringError("custom_scorer is not configured")
    path = Path(str(raw_path))
    if not path.is_absolute():
        path = task.root / path
    spec = importlib.util.spec_from_file_location(f"evalkit_scoring_{task.id}", path)
    if spec is None or spec.loader is None:
        raise ScoringError(f"cannot load custom scorer: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scorer = getattr(module, "score", None)
    if not callable(scorer):
        raise ScoringError(f"custom scorer must define score(ctx): {path}")
    return scorer


def _build_items(
    task: TaskPack,
    verification: dict[str, Any],
    manual_scores: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    checks = {str(check.get("id")): check for check in verification.get("checks", []) if check.get("id")}
    items: list[dict[str, Any]] = []
    for rubric_item in task.rubric_items:
        key = rubric_item.verifier_key or rubric_item.id
        check = checks.get(key)
        manual = _manual_value(manual_scores, rubric_item.id)
        passed = bool(check.get("passed")) if check else _passed_from_manual(manual)
        if passed is None:
            passed = False
        items.append(
            {
                "id": rubric_item.id,
                "title": rubric_item.title,
                "required": rubric_item.required,
                "weight": rubric_item.weight,
                "kind": rubric_item.kind,
                "passed": bool(passed),
                "evidence": (check or {}).get("evidence") if check else None,
                "notes": (check or {}).get("notes", "") if check else "",
                "verifier_key": key,
            }
        )
    return items


def _apply_pass_rule(task: TaskPack, items: list[dict[str, Any]], score: float) -> bool | None:
    if task.scored_only:
        return None
    rule = str(task.scoring.get("pass_rule", "all_required"))
    if rule == "none":
        return None
    if rule == "threshold":
        threshold = float(task.scoring.get("threshold", 80))
        return score >= threshold
    return all(item["passed"] for item in items if item["required"])


def score_run(
    task: TaskPack,
    verification: dict[str, Any],
    *,
    manual_scores: dict[str, Any] | None = None,
    timed_out: bool = False,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    items = _build_items(task, verification, manual_scores)
    strategy = str(task.scoring.get("strategy", "weighted"))
    metrics = dict(verification.get("metrics", {}))
    media = dict(verification.get("media", {}))
    custom_result: dict[str, Any] = {}
    pending_media_review = False

    if strategy == "weighted":
        total_weight = sum(item["weight"] for item in items)
        passed_weight = sum(item["weight"] for item in items if item["passed"])
        task_score = _clamp(100 * passed_weight / total_weight) if total_weight > 0 else 0.0
    elif strategy == "count":
        passed_count = sum(1 for item in items if item["passed"])
        task_score = _clamp(100 * passed_count / len(items)) if items else 0.0
    elif strategy == "f1":
        f1 = metrics.get("f1")
        if f1 is None and metrics.get("precision") is not None and metrics.get("recall") is not None:
            precision = float(metrics["precision"])
            recall = float(metrics["recall"])
            f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        task_score = _clamp(float(f1 or 0) * 100)
    elif strategy == "custom":
        scorer = _load_custom_scorer(task)
        context = {
            "task": task.spec,
            "rubric": task.rubric,
            "checks": verification.get("checks", []),
            "metrics": metrics,
            "media": media,
            "items": items,
            "manual_scores": manual_scores or {},
            "meta": meta or {},
        }
        custom_result = scorer(context)
        if not isinstance(custom_result, dict):
            raise ScoringError("custom scorer must return a dict")
        task_score = _clamp(custom_result.get("task_score", 0))
        metrics.update(custom_result.get("metrics", {}) or {})
        if custom_result.get("media"):
            media.update(custom_result["media"])
    elif strategy == "media":
        hard_items = [item for item in items if item.get("kind") != "quality"]
        hard_pass = all(item["passed"] for item in hard_items if item["required"])
        quality = (manual_scores or {}).get("quality", {})
        if not isinstance(quality, dict):
            quality = {}
        if not quality:
            quality = media.get("quality", {}) if isinstance(media.get("quality"), dict) else {}
        quality_values = [float(value) for value in quality.values() if isinstance(value, (int, float))]
        quality_dimensions = task.media.get("quality_dimensions") or []
        quality_pending = bool(quality_dimensions) and not quality_values and hard_pass
        quality_score = _clamp(sum(quality_values) / len(quality_values) * 20) if quality_values else None
        # Media pass/fail is decided by the hard specification checks. The
        # quality score is recorded as an annotation for human review; it does
        # not turn a hard-spec pass into a failed or pending task.
        task_score = 100.0 if hard_pass else 0.0
        media.update(
            {
                "hard_pass": hard_pass,
                "quality": quality,
                "quality_pending": quality_pending,
                "quality_score": quality_score,
                "note": (
                    "hard specs passed; human quality review pending"
                    if quality_pending
                    else ("hard specs failed" if not hard_pass else "hard specs passed; quality review recorded")
                ),
            }
        )
    else:
        raise ScoringError(f"unknown scoring strategy: {strategy}")

    if custom_result.get("task_score") is not None:
        task_score = _clamp(custom_result["task_score"])
    task_pass = custom_result.get("task_pass")
    if "task_pass" not in custom_result:
        task_pass = _apply_pass_rule(task, items, task_score)
    if task.scored_only and task_pass is None:
        task_pass = None

    any_passed = any(item["passed"] for item in items)
    if timed_out:
        state = "timeout"
    elif task.scored_only:
        state = "scored"
    elif task_pass is True:
        state = "passed"
    elif any_passed or task_score > 0:
        state = "partial"
    else:
        state = "failed"

    if verification.get("manual_required") and not manual_scores:
        state = "awaiting_review"

    critical_failures = custom_result.get("critical_failures")
    if critical_failures is None:
        critical_failures = [item["id"] for item in items if item["required"] and not item["passed"]]

    if task.media_floor:
        media["floor"] = "pass" if media.get("hard_pass") else ("partial" if state == "partial" else "fail")

    return {
        "task_score": round(task_score, 2) if isinstance(task_score, (int, float)) else None,
        "task_pass": task_pass,
        "state": state,
        "critical_failures": critical_failures,
        "breakdown": custom_result.get("breakdown", items),
        "metrics": metrics,
        "media": media,
        "notes": custom_result.get("notes", ""),
        "strategy": strategy,
    }
