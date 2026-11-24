from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from .util import ensure_dir, median, now_iso, read_json, write_json


def _check_offline_directory(directory: Path) -> None:
    job_id = directory.parent.name
    if job_id.startswith("job_") and directory.name.startswith(f"run_{job_id}_"):
        raise ValueError(f"service run directory: {directory}. Use evald report --jobs {job_id} --out DIR")


def load_records(runs_dir: Path) -> list[dict[str, Any]]:
    root = runs_dir.resolve()
    for parent in root.parents:
        _check_offline_directory(parent)
    records: list[dict[str, Any]] = []
    for current, dirs, files in os.walk(root):
        directory = Path(current)
        _check_offline_directory(directory)
        if "run-record.json" not in files:
            # An interrupted evalkit run may already contain a candidate's project.
            if {"workspace", "logs", "output"}.issubset(dirs):
                dirs.clear()
            else:
                dirs.sort()
            continue
        # An execution is one sample, including when its fixtures contain other records.
        dirs.clear()
        path = directory / "run-record.json"
        try:
            record = read_json(path)
            if not isinstance(record, dict):
                raise ValueError("run record must be a JSON object")
        except Exception as exc:  # noqa: BLE001 - report bad artifacts rather than crash
            print(f"warning: cannot read {path}: {exc}")
            continue
        if "frozen_inputs" in record:
            raise ValueError(f"service run record: {path}. Use evald report --jobs JOB_ID --out DIR")
        records.append(record)
    return records


def _group_key(record: dict[str, Any]) -> str:
    return f"{record.get('candidate') or 'unknown'}::{record.get('config_id') or 'unknown'}"


def _task_state(records: list[dict[str, Any]]) -> str:
    states = [str(record.get("outcome") or "") for record in records]
    if not states:
        return "failed"
    if all(state == "scored" for state in states):
        return "scored"
    if all(state == "passed" for state in states):
        return "passed"
    if any(state == "passed" for state in states):
        return "partial"
    for state in ("awaiting_review", "timeout", "partial", "invalid_evaluator", "service_error", "access_blocked", "unsupported_configuration", "failed"):
        if state in states:
            return state
    return states[0]


def _to_float(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    return None


_JUDGE_SEVERITY = {"accept": 0, "review": 1, "reject": 2}


def _judge_overall(record: dict[str, Any]) -> dict[str, Any] | None:
    judge = record.get("judge")
    if not isinstance(judge, dict):
        return None
    overall = judge.get("overall")
    return overall if isinstance(overall, dict) else None


def _judge_flags(record: dict[str, Any]) -> list[Any]:
    judge = record.get("judge")
    if not isinstance(judge, dict):
        return []
    flags = judge.get("red_flags")
    if isinstance(flags, list):
        return flags
    candidates = []
    scores_path = judge.get("scores_path")
    if scores_path:
        candidates.append(Path(str(scores_path)))
    workspace = (record.get("artifacts") or {}).get("workspace")
    if workspace:
        candidates.append(Path(str(workspace)).parent / "judge-scores.json")
    for path in candidates:
        if path.is_file():
            try:
                data = read_json(path)
            except Exception:  # noqa: BLE001 - bad judge artifact should not break the report
                continue
            flags = data.get("red_flags")
            if isinstance(flags, list):
                return flags
    return []


def _worst_recommendation(values: list[str]) -> str | None:
    known = [value for value in values if value in _JUDGE_SEVERITY]
    if not known:
        return None
    return max(known, key=lambda value: _JUDGE_SEVERITY[value])


def _task_key(record: dict[str, Any]) -> str:
    task_id = str(record.get("task_id"))
    dataset = record.get("dataset")
    return f"{task_id}@{dataset}" if dataset else task_id


def _summarise_task(task_id: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [score for record in records if (score := _to_float(record.get("task_score"))) is not None]
    pass_count = sum(1 for record in records if record.get("task_pass") is True)
    scored_count = sum(1 for record in records if record.get("outcome") == "scored")
    state_counts: dict[str, int] = defaultdict(int)
    for record in records:
        state_counts[str(record.get("outcome") or "unknown")] += 1
    first = records[0]
    fixes_values = [
        int(record["task_metrics"]["fixes_fixed"])
        for record in records
        if isinstance(record.get("task_metrics"), dict)
        and isinstance(record["task_metrics"].get("fixes_fixed"), (int, float))
    ]
    fixes_totals = [
        int(record["task_metrics"]["fixes_total"])
        for record in records
        if isinstance(record.get("task_metrics"), dict)
        and isinstance(record["task_metrics"].get("fixes_total"), (int, float))
    ]
    bonus_values = [
        int(record["task_metrics"]["bonus_fixed"])
        for record in records
        if isinstance(record.get("task_metrics"), dict)
        and isinstance(record["task_metrics"].get("bonus_fixed"), (int, float))
    ]
    bonus_totals = [
        int(record["task_metrics"]["bonus_total"])
        for record in records
        if isinstance(record.get("task_metrics"), dict)
        and isinstance(record["task_metrics"].get("bonus_total"), (int, float))
    ]
    judge_overalls = [overall for record in records if (overall := _judge_overall(record))]
    judge_scores = [
        float(overall["score"])
        for overall in judge_overalls
        if isinstance(overall.get("score"), (int, float))
    ]
    judge_confidences = [
        float(overall["confidence"])
        for overall in judge_overalls
        if isinstance(overall.get("confidence"), (int, float))
    ]
    judge_red_flags = sum(len(_judge_flags(record)) for record in records)
    return {
        "task_id": task_id,
        "base_task_id": first.get("task_id") or task_id,
        "dataset": first.get("dataset"),
        "title": first.get("task_title") or first.get("title") or task_id,
        "category": first.get("category", "generic"),
        "axis": first.get("axis", first.get("category", "generic")),
        "points": float(first.get("task_points") or 0),
        "media_floor": bool(first.get("media_floor", False)),
        "scored_only": bool(first.get("scored_only", False)),
        "advanced": bool(first.get("advanced", False)),
        "runs": len(records),
        "mean_score": round(mean(scores), 2) if scores else None,
        "min_score": round(min(scores), 2) if scores else None,
        "max_score": round(max(scores), 2) if scores else None,
        "pass_count": pass_count,
        "scored_count": scored_count,
        "fixes_fixed": max(fixes_values) if fixes_values else None,
        "fixes_total": max(fixes_totals) if fixes_totals else None,
        "bonus_fixed": max(bonus_values) if bonus_values else None,
        "bonus_total": max(bonus_totals) if bonus_totals else None,
        "state": _task_state(records),
        "state_counts": dict(state_counts),
        "judge_runs": len(judge_overalls),
        "judge_score": round(mean(judge_scores), 2) if judge_scores else None,
        "judge_confidence": round(mean(judge_confidences), 2) if judge_confidences else None,
        "judge_recommendation": _worst_recommendation(
            [str(overall.get("recommendation")) for overall in judge_overalls]
        ),
        "judge_red_flags": judge_red_flags,
        "media_hard_pass": any(bool((record.get("media") or {}).get("hard_pass")) for record in records),
        "quality": next(
            (
                (record.get("media") or {}).get("quality")
                for record in records
                if isinstance((record.get("media") or {}).get("quality"), dict)
                and (record.get("media") or {}).get("quality")
            ),
            None,
        ),
    }


def _weighted_score(task_rows: list[dict[str, Any]], categories: set[str]) -> tuple[float | None, float, float]:
    rows = [row for row in task_rows if row["category"] in categories and row["points"] > 0 and row["mean_score"] is not None]
    points = sum(row["points"] for row in rows)
    earned = sum(row["points"] * float(row["mean_score"]) for row in rows)
    if points <= 0:
        return None, 0.0, 0.0
    return round(earned / points, 2), round(points, 2), round(earned, 2)


def _build_candidate(group: list[dict[str, Any]]) -> dict[str, Any]:
    first = group[0]
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in group:
        by_task[_task_key(record)].append(record)
    task_rows = [_summarise_task(task_id, records) for task_id, records in sorted(by_task.items())]
    task_rows.sort(key=lambda row: (row["category"], row["task_id"]))

    dev_score, dev_points, dev_earned = _weighted_score(task_rows, {"development"})
    understanding_score, understanding_points, understanding_earned = _weighted_score(task_rows, {"understanding"})
    core_points = dev_points + understanding_points
    core_score = round((dev_earned + understanding_earned) / core_points, 2) if core_points > 0 else None

    dev_rows = [row for row in task_rows if row["category"] == "development" and not row["scored_only"]]
    dev_pass_runs = sum(row["pass_count"] for row in dev_rows)
    dev_total_runs = sum(row["runs"] for row in dev_rows)
    dev_pass_rate = round(dev_pass_runs / dev_total_runs, 3) if dev_total_runs else None

    media_rows = [row for row in task_rows if row["media_floor"]]
    media_floor_passed = None
    media_quality_passed = None
    if media_rows:
        media_floor_passed = all(row["state"] in ("passed", "partial", "scored", "awaiting_review") for row in media_rows)
        media_quality_passed = all(row["media_hard_pass"] for row in media_rows)

    coverage_count = len(
        [
            row
            for row in task_rows
            if row["category"] in ("development", "understanding") and row["points"] > 0
        ]
    )

    if core_score is None or dev_score is None:
        tier = "unrated"
    elif coverage_count < 5:
        tier = "incomplete"
    elif core_score >= 80 and dev_score >= 75 and media_floor_passed is True:
        tier = "A"
    elif core_score >= 60 and dev_score >= 60:
        tier = "B"
    else:
        tier = "C"

    elapsed_values = [
        value
        for record in group
        if record.get("outcome") in ("passed", "scored")
        and (value := _to_float(record.get("elapsed_seconds"))) is not None
    ]
    first_green_values = [
        value
        for record in group
        if (value := _to_float(record.get("first_green_seconds"))) is not None
    ]
    human_minutes = sum(
        float((record.get("human_actions") or {}).get("active_minutes") or 0) for record in group
    )
    known_costs = [
        value
        for record in group
        if (value := _to_float((record.get("cost") or {}).get("known_total"))) is not None
    ]
    stability: dict[str, Any] = {}
    for task_id, records in by_task.items():
        if len(records) > 1:
            scores = [score for record in records if (score := _to_float(record.get("task_score"))) is not None]
            stability[task_id] = {
                "runs": len(records),
                "pass_count": sum(1 for record in records if record.get("task_pass") is True),
                "min_score": round(min(scores), 2) if scores else None,
                "max_score": round(max(scores), 2) if scores else None,
            }

    judge_runs = 0
    judge_scores: list[float] = []
    judge_confidences: list[float] = []
    judge_deltas: list[float] = []
    judge_recommendations: dict[str, int] = defaultdict(int)
    judge_red_flags_total = 0
    for record in group:
        overall = _judge_overall(record)
        if not overall:
            continue
        judge_runs += 1
        if isinstance(overall.get("score"), (int, float)):
            judge_scores.append(float(overall["score"]))
            auto_score = _to_float(record.get("task_score"))
            if auto_score is not None:
                judge_deltas.append(float(overall["score"]) - auto_score)
        if isinstance(overall.get("confidence"), (int, float)):
            judge_confidences.append(float(overall["confidence"]))
        judge_recommendations[str(overall.get("recommendation") or "unknown")] += 1
        judge_red_flags_total += len(_judge_flags(record))

    axis_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in task_rows:
        axis_rows[row["axis"]].append(row)
    axis_profile = {}
    for axis, rows in sorted(axis_rows.items()):
        scored_rows = [row for row in rows if row["mean_score"] is not None]
        weights = [row["points"] if row["points"] > 0 else 1.0 for row in scored_rows]
        total_weight = sum(weights)
        if total_weight > 0:
            axis_profile[axis] = round(
                sum(weight * float(row["mean_score"]) for weight, row in zip(weights, scored_rows)) / total_weight,
                2,
            )

    return {
        "config_id": first.get("config_id"),
        "candidate": first.get("candidate"),
        "track": first.get("track", "current_configuration"),
        "task_results": {row["task_id"]: row for row in task_rows},
        "dev_score": dev_score,
        "understanding_score": understanding_score,
        "core_score": core_score,
        "core_points": core_points,
        "dev_points": dev_points,
        "understanding_points": understanding_points,
        "dev_autonomous_pass_rate": dev_pass_rate,
        "dev_pass_runs": dev_pass_runs,
        "dev_pass_total_runs": dev_total_runs,
        "coverage": {
            "tasks_executed": len(task_rows),
            "tasks_with_scores": sum(1 for row in task_rows if row["mean_score"] is not None),
        },
        "media_floor": {
            "passed": media_floor_passed,
            "quality_passed": media_quality_passed,
            "tasks": [
                {
                    "task_id": row["task_id"],
                    "state": row["state"],
                    "hard_pass": row["media_hard_pass"],
                    "quality": row["quality"],
                }
                for row in media_rows
            ],
        },
        "efficiency": {
            "deliver_median_seconds": median(elapsed_values),
            "first_green_median_seconds": median(first_green_values),
            "human_minutes": round(human_minutes, 2),
            "cost_known": round(sum(known_costs), 2) if known_costs else None,
            "stability": stability,
        },
        "axis_profile": axis_profile,
        "judge": {
            "runs": judge_runs,
            "mean_score": round(mean(judge_scores), 2) if judge_scores else None,
            "mean_confidence": round(mean(judge_confidences), 2) if judge_confidences else None,
            "mean_delta_vs_auto": round(mean(judge_deltas), 2) if judge_deltas else None,
            "recommendations": dict(judge_recommendations),
            "red_flags_total": judge_red_flags_total,
        },
        "tier": tier,
        "risks": [],
        "recommendation": None,
        "caveats": [],
    }


def build_summary(records: list[dict[str, Any]], title: str = "Agent 评测汇总") -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        groups[_group_key(record)].append(record)
    candidates = [_build_candidate(group) for group in groups.values()]
    candidates.sort(key=lambda item: (item["core_score"] is None, -(item["core_score"] or 0)))

    a_candidates = [candidate for candidate in candidates if candidate["tier"] == "A"]
    b_candidates = [candidate for candidate in candidates if candidate["tier"] == "B"]
    primary = None
    if a_candidates:
        primary = max(a_candidates, key=lambda item: (item["core_score"] or 0, item["dev_score"] or 0))["candidate"]
    elif b_candidates:
        primary = max(b_candidates, key=lambda item: (item["core_score"] or 0, item["dev_score"] or 0))["candidate"]
    elif candidates and any(candidate["tier"] != "incomplete" for candidate in candidates):
        primary = candidates[0]["candidate"]
    conditions = []
    if candidates and all(candidate["tier"] == "incomplete" for candidate in candidates):
        conditions.append("coverage incomplete: fewer than 5 scoring tasks; do not rank")
    not_recommended = [candidate["candidate"] for candidate in candidates if candidate["tier"] == "C"]

    return {
        "schema_version": "0.2",
        "generated_at": now_iso(),
        "framework_version": "0.2",
        "title": title,
        "candidates": candidates,
        "decision": {
            "primary": primary,
            "conditions": conditions,
            "runner_up": candidates[1]["candidate"] if len(candidates) > 1 else None,
            "not_recommended": not_recommended,
            "weight_sensitivity_note": None,
            "evidence_index_path": None,
        },
    }


def _cell(row: dict[str, Any] | None) -> str:
    if not row:
        return "-"
    score = row.get("mean_score")
    if score is None:
        return "-"
    value = f"{score:.0f}"
    if row.get("scored_only"):
        fixes = row.get("fixes_fixed")
        total = row.get("fixes_total")
        bonus = row.get("bonus_fixed")
        bonus_total = row.get("bonus_total")
        if fixes is not None and total:
            if bonus is not None and bonus_total:
                return f"{value} S ({fixes}/{total} + B {bonus}/{bonus_total})"
            return f"{value} S ({fixes}/{total})"
        return f"{value} S"
    state = row.get("state")
    if state == "passed":
        return f"{value} ✓"
    if state == "timeout":
        return f"{value} T"
    if state in ("partial", "awaiting_review"):
        return f"{value} P"
    if state == "failed":
        return f"{value} F"
    return f"{value} ·"


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    def clean(value: Any) -> str:
        return str(value if value is not None else "—").replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(clean(value) for value in row) + " |")
    return "\n".join(lines)


def render_markdown(summary: dict[str, Any]) -> str:
    candidates = summary.get("candidates", [])
    all_tasks: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        for task_id, row in candidate.get("task_results", {}).items():
            all_tasks.setdefault(task_id, row)
    task_ids = sorted(all_tasks, key=lambda task_id: (all_tasks[task_id]["category"], task_id))

    lines: list[str] = []
    lines.append(f"# {summary.get('title', 'Agent 评测汇总')}")
    lines.append("")
    lines.append(f"生成时间：{summary.get('generated_at')}　框架版本：{summary.get('framework_version')}")
    lines.append("")

    cohort = summary.get("cohort")
    if cohort is not None:
        counts = cohort["counts"]
        lines.extend([
            "## 作业完成情况", "",
            "作业 " + "、".join(f"`{job_id}`" for job_id in cohort["job_ids"]), "",
            _md_table(
                ["计划运行", "已结算（scored）", "排队中", "运行中", "失败", "阻塞", "取消", "实际样本"],
                [[counts["total"], counts["scored"], counts["queued"], counts["running"], counts["failed"],
                  counts["blocked"], counts["canceled"], cohort["samples"]]],
            ), "",
        ])
        if "by_agent" in cohort:
            lines.extend([_md_table(
                ["候选配置", "计划运行", "实际样本"],
                [[agent, coverage["planned"], coverage["samples"]] for agent, coverage in sorted(cohort["by_agent"].items())],
            ), ""])
        if not candidates:
            lines.extend(["当前没有可计入统计的数值样本。", ""])
            return "\n".join(lines)
        if cohort["samples"] < counts["total"]:
            lines.extend(["均分和通过率按已取得数值分数的样本计算。", ""])

    lines.append("## 能力矩阵")
    headers = ["候选", *task_ids]
    rows = []
    for candidate in candidates:
        row = [candidate.get("candidate") or candidate.get("config_id")]
        for task_id in task_ids:
            task = candidate.get("task_results", {}).get(task_id)
            cell = _cell(task)
            if cohort is not None:
                cell += f"（{task['runs'] if task else 0} 次）"
            row.append(cell)
        rows.append(row)
    lines.append(_md_table(headers, rows))
    lines.append("")

    lines.append("## 维度分")
    rows = []
    for candidate in candidates:
        rows.append(
            [
                candidate.get("candidate"),
                candidate.get("dev_score"),
                candidate.get("understanding_score"),
                candidate.get("core_score"),
                f"{candidate.get('dev_pass_runs')}/{candidate.get('dev_pass_total_runs')}",
                "通过" if (candidate.get("media_floor") or {}).get("passed") else ("未测" if (candidate.get("media_floor") or {}).get("passed") is None else "缺失"),
                candidate.get("tier"),
            ]
        )
    lines.append(_md_table(["候选", "开发分", "理解分", "核心分", "开发通过", "媒体底线", "建议码"], rows))
    lines.append("")

    judge_rows = []
    for candidate in candidates:
        for task_id, row in candidate.get("task_results", {}).items():
            if row.get("judge_runs"):
                auto = row.get("mean_score")
                judged = row.get("judge_score")
                delta = round(judged - auto, 2) if auto is not None and judged is not None else None
                judge_rows.append(
                    [
                        candidate.get("candidate"),
                        row.get("dataset") or "—",
                        row.get("base_task_id") or task_id,
                        auto,
                        judged,
                        delta,
                        row.get("judge_confidence"),
                        row.get("judge_recommendation"),
                        row.get("judge_red_flags"),
                    ]
                )
    if judge_rows:
        lines.append("## AI Judge（实现质量）")
        lines.append("")
        has_dataset = any(row[1] != "—" for row in judge_rows)
        if has_dataset:
            headers = ["候选", "数据集", "任务", "自动分", "Judge 分", "差值", "置信度", "建议", "红旗"]
        else:
            headers = ["候选", "任务", "自动分", "Judge 分", "差值", "置信度", "建议", "红旗"]
            judge_rows = [[row[0], *row[2:]] for row in judge_rows]
        lines.append(_md_table(headers, judge_rows))
        lines.append("")
        lines.append("Judge 分不改变自动分与档位，只用于发现验收覆盖不到的边界、实现质量和过度声明。")
        lines.append("")

    lines.append("## 媒体底线")
    media_rows = []
    for candidate in candidates:
        for item in (candidate.get("media_floor") or {}).get("tasks", []):
            media_rows.append(
                [
                    candidate.get("candidate"),
                    item.get("task_id"),
                    item.get("state"),
                    "是" if item.get("hard_pass") else "否",
                    item.get("quality") or "待评",
                ]
            )
    lines.append(_md_table(["候选", "任务", "状态", "硬性通过", "质量分"], media_rows))
    lines.append("")

    lines.append("## 效率")
    rows = []
    for candidate in candidates:
        efficiency = candidate.get("efficiency") or {}
        rows.append(
            [
                candidate.get("candidate"),
                efficiency.get("deliver_median_seconds"),
                efficiency.get("first_green_median_seconds"),
                efficiency.get("human_minutes"),
                efficiency.get("cost_known"),
            ]
        )
    lines.append(_md_table(["候选", "交付中位数(s)", "首次绿灯中位数(s)", "人工分钟", "已知费用"], rows))
    lines.append("")

    axes = sorted({axis for candidate in candidates for axis in candidate.get("axis_profile", {})})
    if axes:
        lines.append("## 六轴画像")
        rows = []
        for candidate in candidates:
            rows.append([candidate.get("candidate"), *[candidate.get("axis_profile", {}).get(axis) for axis in axes]])
        lines.append(_md_table(["候选", *axes], rows))
        lines.append("")

    lines.append("## 决策建议")
    decision = summary.get("decision") or {}
    lines.append(f"- 首选：{decision.get('primary') or '—'}")
    lines.append(f"- 备选：{decision.get('runner_up') or '—'}")
    lines.append(f"- 不推荐：{', '.join(decision.get('not_recommended') or []) or '—'}")
    lines.append("")
    lines.append("图例：`✓` 通过，`S` 纯计分，`P` 部分完成/待评审，`T` 超时，`F` 失败，`-` 未运行。")
    lines.append("")
    lines.append("`建议码` A/B/C 只是报告综合建议，不是 T1–T5 档位；档位以 `tiers.md` 为准。")
    lines.append("")
    return "\n".join(lines)


def write_report(
    records: list[dict[str, Any]], out_dir: Path, *, title: str = "Agent 评测汇总", cohort: dict | None = None,
) -> dict[str, Any]:
    ensure_dir(out_dir)
    summary = build_summary(records, title=title)
    if cohort is not None:
        summary["cohort"] = cohort
    write_json(out_dir / "summary.json", summary)
    (out_dir / "summary.md").write_text(render_markdown(summary), encoding="utf-8")
    return summary
