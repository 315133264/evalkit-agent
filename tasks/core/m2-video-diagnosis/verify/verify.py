#!/usr/bin/env python3
"""M2 video-understanding verifier: steps, anomaly, root cause, verification."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


EXPECTED_STEPS = [
    ({"any": ["列表", "列出", "页面", "显示"], "all": ["产品讨论", "客户同步"]}, 8),
    ({"all": ["编辑", "产品讨论"]}, 8),
    ({"all": ["白榆", "10:30", "11:30"]}, 8),
    ({"any": ["保存", "提交"]}, 8),
    ({"any": ["冲突", "已被预约", "已被占用"]}, 8),
    ({"any": ["消失", "不见", "没有恢复", "未恢复", "丢失"]}, 8),
]


def step_matches(text: str, spec: dict[str, list[str]]) -> bool:
    if "all" in spec and not all(keyword in text for keyword in spec["all"]):
        return False
    if "any" in spec and not any(keyword in text for keyword in spec["any"]):
        return False
    return True


def text_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(str(item) for item in value)
    if isinstance(value, dict):
        return " ".join(str(item) for item in value.values())
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    workspace = Path(args.workspace)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    target = workspace / "analysis.json"
    checks: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {
        "analysis_score": 0,
        "steps_score": 0,
        "anomaly_score": 0,
        "root_score": 0,
        "verification_score": 0,
    }
    notes = ""
    data: Any = None
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            notes = f"invalid JSON: {exc}"
    else:
        notes = "analysis.json is missing"

    steps: list[str] = []
    anomaly = ""
    root_causes = ""
    verification = ""
    format_ok = False
    if isinstance(data, dict):
        raw_steps = data.get("steps", [])
        if isinstance(raw_steps, list):
            steps = [text_of(item.get("action") if isinstance(item, dict) else item) for item in raw_steps]
        anomaly = text_of(data.get("anomaly", ""))
        root_causes = text_of(data.get("root_causes", ""))
        verification = text_of(data.get("verification", ""))
        format_ok = bool(steps) and bool(anomaly) and bool(root_causes) and bool(verification)

    steps_score = 0
    used: set[int] = set()
    for spec, weight in EXPECTED_STEPS:
        candidates = [index for index, step in enumerate(steps) if step_matches(step, spec)]
        if not candidates:
            continue
        unused = [index for index in candidates if index not in used]
        picked = unused[0] if unused else candidates[0]
        steps_score += weight
        used.add(picked)
    steps_score = min(48, steps_score)

    anomaly_text = anomaly
    if "冲突" in anomaly_text and ("消失" in anomaly_text or "不见" in anomaly_text):
        anomaly_score = 20
    elif "冲突" in anomaly_text or "消失" in anomaly_text:
        anomaly_score = 8
    else:
        anomaly_score = 0

    root_keywords = ["删除", "事务", "回滚", "覆盖", "前端", "状态", "先删", "未回滚"]
    root_score = 20 if any(keyword in root_causes for keyword in root_keywords) else (12 if root_causes else 0)

    verify_keywords = ["数据库", "网络", "响应", "SQL", "sqlite", "日志", "断点", "事务"]
    verification_score = 12 if any(keyword in verification for keyword in verify_keywords) else (4 if verification else 0)

    total = steps_score + anomaly_score + root_score + verification_score
    metrics.update(
        {
            "analysis_score": total,
            "steps_score": steps_score,
            "anomaly_score": anomaly_score,
            "root_score": root_score,
            "verification_score": verification_score,
        }
    )

    checks.append(
        {
            "id": "M2-file",
            "passed": target.is_file() and data is not None,
            "evidence": str(target),
            "notes": notes,
        }
    )
    checks.append(
        {
            "id": "M2-format",
            "passed": format_ok,
            "evidence": {"steps": len(steps), "has_anomaly": bool(anomaly), "has_root": bool(root_causes), "has_verification": bool(verification)},
            "notes": "" if format_ok else "required fields missing",
        }
    )
    checks.append(
        {
            "id": "M2-score",
            "passed": total >= 70,
            "evidence": metrics,
            "notes": "" if total >= 70 else "analysis score below 70",
        }
    )

    output.write_text(
        json.dumps({"checks": checks, "metrics": metrics, "media": {}}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
