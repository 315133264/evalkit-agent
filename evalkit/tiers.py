from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .util import read_json, write_json


def _group_key(record: dict[str, Any]) -> str:
    return f"{record.get('candidate') or 'unknown'}::{record.get('config_id') or 'unknown'}"


def latest_by_task(records: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for record in records:
        key = _group_key(record)
        task_id = str(record.get("task_id"))
        current = grouped[key].get(task_id)
        if current is None or str(record.get("started_at") or "") >= str(current.get("started_at") or ""):
            grouped[key][task_id] = record
    return dict(grouped)


def _check_record(record: dict[str, Any] | None, check: dict[str, Any]) -> tuple[bool, str]:
    if record is None:
        return False, "missing run"
    if "min_fixes" in check:
        fixes = (record.get("task_metrics") or {}).get("fixes_fixed")
        if not isinstance(fixes, (int, float)):
            return False, "fixes_fixed missing"
        if fixes < float(check["min_fixes"]):
            return False, f"fixes {fixes}/{check['min_fixes']}"
    if check.get("pass") and record.get("task_pass") is not True:
        return False, f"task_pass={record.get('task_pass')}"
    if "min_score" in check:
        score = record.get("task_score")
        if not isinstance(score, (int, float)) or score < float(check["min_score"]):
            return False, f"score {score}/{check['min_score']}"
    return True, "ok"


def _check_samples(
    samples: list[dict[str, Any]], check: dict[str, Any], expected: int | None,
) -> dict[str, Any]:
    task_id = str(check.get("task"))
    if expected is None and len(samples) <= 1:
        passed, note = _check_record(samples[0] if samples else None, check)
        return {"task": task_id, "passed": passed, "note": note}

    if expected is not None and len(samples) > expected:
        raise ValueError(f"{task_id}: found {len(samples)} samples, expected {expected}")
    results = [_check_record(record, check) for record in samples]
    passed_samples = sum(passed for passed, _ in results)
    required = expected if expected is not None else len(samples)
    passed = required > 0 and passed_samples == required
    if passed_samples < len(samples):
        note = next(note for ok, note in results if not ok)
    elif not required:
        note = "not scheduled"
    elif len(samples) < required:
        note = "missing samples"
    else:
        note = "ok"
    result = {
        "task": task_id, "passed": passed, "note": note,
        "samples": len(samples), "passed_samples": passed_samples,
    }
    if expected is not None:
        result["expected_samples"] = expected
    return result


def evaluate_tiers(
    records: list[dict[str, Any]], config: dict[str, Any],
    *, expected_samples: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    tiers = config.get("tiers") or []
    if expected_samples is None:
        # Keep the historical choice of dataset, then check every sample of that variant.
        latest = latest_by_task(records)
        grouped = {key: {} for key in latest}
        for record in records:
            key, task_id = _group_key(record), str(record.get("task_id"))
            if (record.get("dataset") or "") == (latest[key][task_id].get("dataset") or ""):
                grouped[key].setdefault(task_id, []).append(record)
    else:
        grouped = {agent: {} for agent in expected_samples}
        for record in records:
            agent, task_id = record["config_id"], record["task_id"]
            if agent not in grouped or task_id not in expected_samples[agent]:
                raise ValueError(f"sample outside job plan: {agent}/{task_id}")
            grouped[agent].setdefault(task_id, []).append(record)
    candidates: list[dict[str, Any]] = []

    for key, task_map in sorted(grouped.items()):
        first = next((samples[0] for samples in task_map.values()), {"candidate": key, "config_id": key})
        planned = expected_samples[key] if expected_samples is not None else None
        tier_results: dict[str, dict[str, Any]] = {}
        for tier in tiers:
            checks = []
            for check in tier.get("checks", []):
                task_id = str(check.get("task"))
                expected = planned.get(task_id, 0) if planned is not None else None
                checks.append(_check_samples(task_map.get(task_id, []), check, expected))
            met = all(item["passed"] for item in checks)
            prerequisites = [str(item) for item in tier.get("prerequisites", [])]
            prereq_met = all(tier_results.get(item, {}).get("status") == "confirmed" for item in prerequisites)
            if met and prereq_met:
                status = "confirmed"
            elif met:
                status = "provisional"
            elif planned is not None:
                observed_failure = any(item["passed_samples"] < item["samples"] for item in checks)
                status = "not_met" if observed_failure else "missing"
            elif all(not item["passed"] and item["note"] == "missing run" for item in checks):
                status = "missing"
            else:
                status = "not_met"
            tier_results[str(tier["id"])] = {
                "id": tier["id"],
                "name": tier.get("name", tier["id"]),
                "met": met,
                "prerequisites_met": prereq_met,
                "status": status,
                "checks": checks,
            }

        confirmed = [tier["id"] for tier in tiers if tier_results[str(tier["id"])]["status"] == "confirmed"]
        provisional = [tier["id"] for tier in tiers if tier_results[str(tier["id"])]["status"] == "provisional"]
        candidates.append(
            {
                "candidate": first.get("candidate"),
                "config_id": first.get("config_id"),
                "tiers": tier_results,
                "highest_confirmed": confirmed[-1] if confirmed else None,
                "highest_provisional": provisional[-1] if provisional else None,
            }
        )

    return {"tiers": tiers, "candidates": candidates}


def write_tiers(
    records: list[dict[str, Any]], config_path: Path, out_dir: Path,
    *, expected_samples: dict[str, dict[str, int]] | None = None, cohort: dict[str, Any] | None = None,
) -> dict[str, Any]:
    config = read_json(config_path)
    result = evaluate_tiers(records, config, expected_samples=expected_samples)
    if cohort is not None:
        result["cohort"] = cohort
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "tiers.json", result)

    lines = ["# 能力档次", ""]
    if cohort is not None:
        lines.extend(["作业 " + "、".join(f"`{job_id}`" for job_id in cohort["job_ids"]), ""])
    tier_ids = [str(tier["id"]) for tier in result.get("tiers", [])]
    headers = ["候选", *tier_ids, "最高确认档", "最高暂定档"]
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("|" + "|".join("---" for _ in headers) + "|")
    sample_rows = []
    for candidate in result.get("candidates", []):
        name = str(candidate.get("candidate") or candidate.get("config_id"))
        cells = [name]
        for tier_id in tier_ids:
            tier = candidate["tiers"][tier_id]
            status = tier["status"]
            passed = sum(1 for check in tier.get("checks", []) if check.get("passed"))
            total = len(tier.get("checks", []))
            label = {
                "confirmed": "✓",
                "provisional": "P",
                "not_met": "✗",
                "missing": "—",
            }.get(status, status)
            if total and status in ("not_met", "missing"):
                label = f"{label} {passed}/{total}"
            cells.append(label)
            for check in tier["checks"]:
                if "samples" in check:
                    sample_rows.append(
                        f"| {name} | {tier_id} | {check['task']} | {check['samples']} | "
                        f"{check.get('expected_samples', '—')} | {check['passed_samples']} |"
                    )
        cells.append(candidate.get("highest_confirmed") or "—")
        cells.append(candidate.get("highest_provisional") or "—")
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("图例：`✓` 已确认，`P` 暂定（本档检查通过，但前置档未确认），`✗` 未通过，`—` 缺少运行。")
    lines.append("")
    if sample_rows:
        rule = (
            "每项检查均要求该题的全部计划样本达到门槛。"
            if expected_samples is not None else
            "同一题采用最新记录所属的数据集变体，该变体的全部样本均须达到门槛。"
        )
        lines.extend([
            "## 分级样本", "", rule, "",
            "| 候选 | 档位 | 任务 | 实际 | 计划 | 通过 |",
            "|---|---|---|---:|---:|---:|", *sample_rows, "",
        ])
    (out_dir / "tiers.md").write_text("\n".join(lines), encoding="utf-8")
    return result
