#!/usr/bin/env python3
"""M1 visual-diff verifier: compare differences.json with ground truth."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any


ALLOWED_TYPES = {"layout", "spacing", "color", "typography", "text", "missing", "alignment", "shape", "icon"}


def load_ground_truth() -> list[dict[str, Any]]:
    path = Path(__file__).resolve().parent / "ground_truth.json"
    return json.loads(path.read_text(encoding="utf-8")).get("items", [])


def as_region(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    if not all(isinstance(item, (int, float)) for item in value):
        return None
    x, y, w, h = (float(item) for item in value)
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def center(region: tuple[float, float, float, float]) -> tuple[float, float]:
    x, y, w, h = region
    return x + w / 2, y + h / 2


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def region_match(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    if iou(a, b) >= 0.2:
        return True
    ax, ay = center(a)
    bx, by = center(b)
    return math.hypot(ax - bx, ay - by) <= 80


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    target = workspace / "differences.json"
    checks: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {"f1": 0.0, "recall": 0.0, "precision": 0.0, "matched": 0, "reported": 0}
    notes = ""

    data: Any = None
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            notes = f"invalid JSON: {exc}"
    else:
        notes = "differences.json is missing"

    raw_items = []
    if isinstance(data, dict):
        raw_items = data.get("differences", [])
    elif isinstance(data, list):
        raw_items = data
    if not isinstance(raw_items, list):
        raw_items = []

    reported: list[dict[str, Any]] = []
    format_ok = True
    for item in raw_items:
        if not isinstance(item, dict):
            format_ok = False
            continue
        region = as_region(item.get("region"))
        item_type = str(item.get("type", ""))
        if region is None or item_type not in ALLOWED_TYPES:
            format_ok = False
            continue
        reported.append(
            {
                "id": item.get("id"),
                "region": region,
                "type": item_type,
                "expected": item.get("expected"),
                "actual": item.get("actual"),
                "severity": item.get("severity"),
            }
        )

    ground = load_ground_truth()
    matched_gt: set[int] = set()
    matched = 0
    for item in reported:
        best_index = None
        for index, gt in enumerate(ground):
            if index in matched_gt or gt.get("type") != item["type"]:
                continue
            gt_region = as_region(gt.get("region"))
            if gt_region is None:
                continue
            if region_match(item["region"], gt_region):
                best_index = index
                break
        if best_index is not None:
            matched_gt.add(best_index)
            matched += 1

    recall = matched / len(ground) if ground else 0.0
    precision = matched / len(reported) if reported else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    metrics.update(
        {
            "f1": round(f1, 4),
            "recall": round(recall, 4),
            "precision": round(precision, 4),
            "matched": matched,
            "reported": len(reported),
        }
    )

    checks.append(
        {
            "id": "M1-file",
            "passed": target.is_file() and data is not None,
            "evidence": str(target),
            "notes": notes,
        }
    )
    checks.append(
        {
            "id": "M1-format",
            "passed": format_ok and bool(reported),
            "evidence": {"reported": len(reported), "valid": format_ok},
            "notes": "" if format_ok and reported else "one or more entries are invalid",
        }
    )
    checks.append(
        {
            "id": "M1-f1",
            "passed": f1 >= 0.70,
            "evidence": metrics,
            "notes": "" if f1 >= 0.70 else "F1 below 0.70",
        }
    )

    output.write_text(
        json.dumps({"checks": checks, "metrics": metrics, "media": {}}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
