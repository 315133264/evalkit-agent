from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from .loader import load_task
from .runner import rescore_run
from .util import ensure_dir, now_iso, read_json, write_json


MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov", ".webm"}


def _media_files(run_dir: Path) -> list[Path]:
    for folder in (run_dir / "output", run_dir / "workspace"):
        if not folder.is_dir():
            continue
        files = [
            path
            for path in sorted(folder.rglob("*"))
            if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES
        ]
        if files:
            return files
    return []


def init_review(run_dir: Path) -> dict[str, Any]:
    record = read_json(run_dir / "run-record.json")
    task_path = record.get("artifacts", {}).get("task_pack")
    if not task_path:
        raise FileNotFoundError("task_pack is not recorded")
    task = load_task(Path(task_path))

    review_dir = ensure_dir(run_dir / "review")
    quality_dimensions = list(task.media.get("quality_dimensions", []))
    if not quality_dimensions and task.category in ("image", "video"):
        quality_dimensions = ["visual_quality", "consistency"] + (["motion"] if task.category == "video" else [])

    artifacts: list[dict[str, Any]] = []
    mapping: dict[str, str] = {}
    for index, path in enumerate(_media_files(run_dir), start=1):
        anonymous_id = f"A{index}"
        target = review_dir / f"{anonymous_id}{path.suffix.lower()}"
        shutil.copy2(path, target)
        mapping[anonymous_id] = str(path)
        artifacts.append(
            {
                "anonymous_id": anonymous_id,
                "file": target.name,
                "quality": {dimension: None for dimension in quality_dimensions},
                "notes": None,
            }
        )

    checks = [
        {
            "id": item.id,
            "title": item.title,
            "required": item.required,
            "weight": item.weight,
            "passed": None,
            "notes": None,
        }
        for item in task.rubric_items
        if item.manual or task.verification.get("mode") == "manual"
    ]

    sheet = {
        "schema_version": "0.1",
        "generated_at": now_iso(),
        "review_id": f"review-{uuid4().hex[:8]}",
        "task_id": task.id,
        "title": task.title,
        "instructions": "按题面和公开验收清单评分。quality 使用 1–5 分；checks 填 true/false。",
        "quality_dimensions": quality_dimensions,
        "checks": checks,
        "artifacts": artifacts,
    }
    write_json(run_dir / "review-sheet.json", sheet)
    write_json(
        run_dir / "review-map.json",
        {
            "review_id": sheet["review_id"],
            "run_id": record.get("run_id"),
            "candidate": record.get("candidate"),
            "artifacts": mapping,
        },
    )
    return sheet


def apply_review(run_dir: Path, scores_path: Path) -> dict[str, Any]:
    sheet = read_json(run_dir / "review-sheet.json")
    scores = read_json(scores_path)
    if not isinstance(scores, dict):
        raise ValueError("scores file must be a JSON object")

    quality_values: dict[str, list[float]] = {}
    artifact_by_id = {item["anonymous_id"]: item for item in sheet.get("artifacts", [])}
    for item in scores.get("artifacts", []):
        anonymous_id = item.get("anonymous_id")
        if anonymous_id not in artifact_by_id:
            continue
        quality = item.get("quality") or {}
        for dimension, value in quality.items():
            if isinstance(value, (int, float)):
                quality_values.setdefault(dimension, []).append(float(value))

    merged_quality = {
        dimension: round(sum(values) / len(values), 2)
        for dimension, values in quality_values.items()
        if values
    }

    manual_checks: dict[str, Any] = {}
    for item in scores.get("checks", []):
        if item.get("id"):
            manual_checks[str(item["id"])] = {
                "passed": bool(item.get("passed")),
                "notes": item.get("notes", ""),
            }

    manual_scores = {"checks": manual_checks, "quality": merged_quality}
    write_json(run_dir / "manual-scores.json", manual_scores)

    verification_path = run_dir / "verification.json"
    verification = read_json(verification_path)
    if merged_quality:
        media = verification.setdefault("media", {})
        media["quality"] = merged_quality
    if manual_checks:
        checks = verification.setdefault("checks", [])
        by_id = {check.get("id"): check for check in checks}
        for check_id, value in manual_checks.items():
            if check_id in by_id:
                by_id[check_id]["passed"] = value["passed"]
                by_id[check_id]["notes"] = value["notes"]
            else:
                checks.append({"id": check_id, "passed": value["passed"], "notes": value["notes"]})
    write_json(verification_path, verification)

    record = read_json(run_dir / "run-record.json")
    blind_scores = []
    for item in sheet.get("artifacts", []):
        anonymous_id = item["anonymous_id"]
        match = next((score for score in scores.get("artifacts", []) if score.get("anonymous_id") == anonymous_id), None)
        quality = (match or {}).get("quality") or {}
        blind_scores.append(
            {
                "reviewer_id": scores.get("reviewer_id", "reviewer-1"),
                "anonymous_artifact_id": anonymous_id,
                "artifact_type": "video" if str(item.get("file", "")).lower().endswith((".mp4", ".mov", ".webm")) else "image",
                "visual_quality_1_to_5": quality.get("visual_quality"),
                "consistency_1_to_5": quality.get("consistency"),
                "motion_1_to_5": quality.get("motion"),
                "notes": (match or {}).get("notes"),
            }
        )
    record["blind_scores"] = blind_scores
    write_json(run_dir / "run-record.json", record)

    return rescore_run(run_dir)
