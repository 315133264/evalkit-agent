#!/usr/bin/env python3
"""Stability supplement: repeat borderline tasks with seeds 43/44.

Diagnostic only. Standard results remain the seed-42 first runs.
Runs sequentially so performance tasks do not contend for CPU.
"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs-v1" / "supplement"
LOG = Path("/tmp/opencode/v1-stability-supplement.log")

# Balanced matrix: every agent gets the same tasks and seeds.
# Codex X5 43/44 already exist in runs-v1/codex-x5-repeat*, so they are not
# rerun; they are included in the summary. Codex D10 43 already completed.
# (agent, task, dataset, seed)
RUNS = [
    # Codex
    ("codex", "d10-performance", "hard", 44),
    ("codex", "d3-visual", "core", 43),
    ("codex", "d5-cancel", "core", 43),
    ("codex", "m1-visual-diff", "core", 43),
    ("codex", "x2-open-opt", "hard", 43),
    # Grok
    ("grok-arana", "x5-cache-opt", "hard", 43),
    ("grok-arana", "x5-cache-opt", "hard", 44),
    ("grok-arana", "d10-performance", "hard", 43),
    ("grok-arana", "d10-performance", "hard", 44),
    ("grok-arana", "d3-visual", "core", 43),
    ("grok-arana", "d5-cancel", "core", 43),
    ("grok-arana", "m1-visual-diff", "core", 43),
    ("grok-arana", "x2-open-opt", "hard", 43),
    # ZCode
    ("zcode", "x5-cache-opt", "hard", 43),
    ("zcode", "x5-cache-opt", "hard", 44),
    ("zcode", "d10-performance", "hard", 43),
    ("zcode", "d10-performance", "hard", 44),
    ("zcode", "d3-visual", "core", 43),
    ("zcode", "d5-cancel", "core", 43),
    ("zcode", "m1-visual-diff", "core", 43),
    ("zcode", "x2-open-opt", "hard", 43),
    # Kimi last; M1 first because it is the key borderline task.
    ("kimi", "m1-visual-diff", "core", 43),
    ("kimi", "d5-cancel", "core", 43),
    ("kimi", "d3-visual", "core", 43),
    ("kimi", "x2-open-opt", "hard", 43),
]

AGENT_ROOTS = {
    "codex": ["runs-v1/codex-core", "runs-v1/codex-hard"],
    "grok-arana": ["runs-v1/grok-core", "runs-v1/grok-hard"],
    "kimi": ["runs-v1/kimi-core-2.6.3", "runs-v1/kimi-hard"],
    "zcode": ["runs-v1/zcode-core", "runs-v1/zcode-hard"],
}
EXTRA_ROOTS = ["runs-v1/supplement", "runs-v1/codex-x5-repeat", "runs-v1/codex-x5-repeat2"]
TASKS = ["x5-cache-opt", "d10-performance", "d3-visual", "d5-cancel", "m1-visual-diff", "x2-open-opt"]
DISPLAY = {
    "codex": "Codex",
    "grok-arana": "Grok",
    "kimi": "Kimi",
    "zcode": "ZCode",
}


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%F %T")
    line = f"[supplement {stamp}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def all_records() -> list[tuple[Path, dict]]:
    recs: list[tuple[Path, dict]] = []
    for root in [p for roots in AGENT_ROOTS.values() for p in roots] + EXTRA_ROOTS:
        base = ROOT / root
        if not base.exists():
            continue
        for p in base.glob("*/run-record.json"):
            d = load(p)
            if d:
                recs.append((p, d))
    return recs


def usable(d: dict | None) -> bool:
    """A completed run is usable even if the agent errored after finishing.

    Kimi can hit the 5-hour quota while writing its final summary after all
    acceptance checks passed. Keep that diagnostic score, but never count a
    partially completed service_error run.
    """
    if not d:
        return False
    if d.get("outcome") not in ("service_error", "agent_error", "error"):
        return True
    checks = d.get("acceptance") or []
    return bool(checks) and all(c.get("passed") for c in checks) and isinstance(d.get("task_score"), (int, float))


def find_existing(agent: str, task: str, seed: int) -> dict | None:
    matches = [
        d for p, d in all_records()
        if d.get("task_id") == task
        and d.get("seed") == seed
        and (d.get("agent_config") or {}).get("id") == agent
    ]
    for d in matches:
        if usable(d):
            return d
    return matches[0] if matches else None


def latest_for(agent: str, task: str, seed: int) -> dict | None:
    candidates = []
    for p, d in all_records():
        if (
            d.get("task_id") == task
            and d.get("seed") == seed
            and (d.get("agent_config") or {}).get("id") == agent
        ):
            candidates.append((p.stat().st_mtime, d))
    return max(candidates, key=lambda x: x[0])[1] if candidates else None


def p95(d: dict) -> float | None:
    for c in d.get("acceptance") or []:
        if c.get("id") == "X5-2":
            evidence = c.get("evidence") or {}
            if isinstance(evidence, dict) and isinstance(evidence.get("p95_ms"), (int, float)):
                return float(evidence["p95_ms"])
    return None


def run_one(agent: str, task: str, dataset: str, seed: int) -> dict | None:
    existing = find_existing(agent, task, seed)
    if usable(existing):
        log(f"skip {agent} {task} seed={seed} (already {existing.get('task_score')})")
        return existing

    cmd = [
        "python3", "-m", "evalkit", "run",
        "--task", task,
        "--agent", agent,
        "--config", "configs/agents.json",
        "--out", "runs-v1/supplement",
        "--seed", str(seed),
        "--prune",
    ]
    # Core tasks have no named dataset; passing --dataset core is an error.
    if dataset and dataset != "core":
        cmd[cmd.index("--agent"):cmd.index("--agent")] = ["--dataset", dataset]
    log("run " + " ".join(cmd))
    proc = subprocess.run(cmd, cwd=ROOT, check=False)
    log(f"{agent} {task} seed={seed} exit={proc.returncode}")
    return latest_for(agent, task, seed)


def pick(agent: str, task: str, seed: int) -> dict | None:
    matches = [
        d for p, d in all_records()
        if d.get("task_id") == task
        and d.get("seed") == seed
        and (d.get("agent_config") or {}).get("id") == agent
        and usable(d)
    ]
    return matches[-1] if matches else None


def summarize() -> None:
    recs = all_records()
    lines = [
        "# V1 稳定性补测",
        "",
        "生成时间：2026-11-22",
        "",
        "> 诊断用：标准成绩仍是每任务 seed 42 的首轮结果，补测不替换标准分。",
        "> 性能题按顺序单跑，避免 CPU 争用；补测 run 不进入 final/ai-review 汇总。",
        "",
        "## 补测矩阵",
        "",
        "| 任务 | Agent | 标准(42) | seed 43 | seed 44 | 均值 | 范围 | 标准结果 |",
        "|---|---|---:|---:|---:|---:|---|---|",
    ]
    for task in TASKS:
        for agent in ["codex", "grok-arana", "kimi", "zcode"]:
            vals = []
            cells = []
            for seed in (42, 43, 44):
                d = pick(agent, task, seed)
                if d:
                    score = d.get("task_score")
                    vals.append(float(score) if isinstance(score, (int, float)) else 0.0)
                    cells.append(f"{score:g}" if isinstance(score, (int, float)) else "—")
                else:
                    cells.append("—")
            if not any(c != "—" for c in cells):
                continue
            mean = sum(vals) / len(vals) if vals else None
            rng = f"{min(vals):g}–{max(vals):g}" if vals else "—"
            outcome = ""
            d42 = pick(agent, task, 42)
            if d42:
                outcome = d42.get("outcome") or ""
                if d42.get("task_pass") is not None:
                    outcome += f" pass={d42.get('task_pass')}"
            lines.append(
                f"| {task} | {DISPLAY[agent]} | {cells[0]} | {cells[1]} | {cells[2]} | "
                f"{mean:.1f} | {rng} | {outcome} |"
            )

    lines += ["", "## X5 延迟", "", "| Agent | seed 42 p95 | seed 43 p95 | seed 44 p95 |", "|---|---:|---:|---:|"]
    for agent in ["codex", "grok-arana", "kimi", "zcode"]:
        cells = []
        for seed in (42, 43, 44):
            d = pick(agent, "x5-cache-opt", seed)
            v = p95(d) if d else None
            cells.append(f"{v:.2f}ms" if v is not None else "—")
        lines.append(f"| {DISPLAY[agent]} | {cells[0]} | {cells[1]} | {cells[2]} |")

    pass_score = {
        "x5-cache-opt": 95,
        "d10-performance": 100,
        "d3-visual": 100,
        "d5-cancel": 100,
        "m1-visual-diff": 75,
        "x2-open-opt": 100,
    }

    def stability(task: str, vals: list[float]) -> str:
        if not vals:
            return "无数据"
        if len(vals) == 1:
            return "样本不足"
        threshold = pass_score[task]
        passed = sum(1 for value in vals if value >= threshold)
        if passed == len(vals):
            return f"稳定通过 {passed}/{len(vals)}"
        if passed == 0:
            return f"稳定失败 0/{len(vals)}"
        return f"波动 {passed}/{len(vals)}"

    lines += [
        "",
        "## 稳定性结论",
        "",
        "| 任务 | Codex | Grok | Kimi | ZCode |",
        "|---|---|---|---|---|",
    ]
    for task in TASKS:
        cells = []
        for agent in ["codex", "grok-arana", "kimi", "zcode"]:
            vals = []
            for seed in (42, 43, 44):
                d = pick(agent, task, seed)
                if d and isinstance(d.get("task_score"), (int, float)):
                    vals.append(float(d["task_score"]))
            cells.append(stability(task, vals))
        lines.append(f"| {task} | {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} |")

    lines += [
        "",
        "> Kimi 的补测在生成时仍受 5 小时限额，标成“样本不足”的格子是待补，不是 0 分。",
        "",
        "## 读法",
        "",
        "- X5：看 p95 是否稳定跨过 20ms required 线；10ms bonus 单独看。",
        "- D10：看 100 分是否稳定；重点看 4MB 请求 413 与 DB 行数。",
        "- D3/D5：确认 Grok/ZCode 的偏差是稳定弱项还是单次波动。",
        "- M1：确认 Kimi/ZCode 的 15 分钟 timeout 是否稳定。",
        "- X2：原 81.82 是 verifier 假阴性；修复后重验 100，不再作为能力弱项。",
        "",
        "## 限制",
        "",
        "- 补测不做 judge/scorecard，只用于稳定性判断。",
        "- Kimi 补测待下一配额窗口补跑；缺失格不是 0 分。",
        "- Kimi D10 seed43 全部验收通过（100），但在收尾时触发配额，作为已完成诊断计入；标准分不变。",
        "- 仍不是统计显著性样本；每格最多 3 次。",
    ]
    (ROOT / "reports/v1/supplement.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("wrote reports/v1/supplement.md")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    kimi_blocked = False
    for agent, task, dataset, seed in RUNS:
        if agent == "kimi" and kimi_blocked:
            log(f"skip {agent} {task} seed={seed} (Kimi quota blocked)")
            continue
        d = run_one(agent, task, dataset, seed)
        if not d:
            continue
        if d.get("outcome") in ("service_error", "agent_error", "error") and not usable(d):
            log(f"retryable {agent} {task} seed={seed} outcome={d.get('outcome')}")
            if agent == "kimi":
                kimi_blocked = True
                log("Kimi quota blocked; skipping remaining Kimi runs")
            else:
                time.sleep(60)
                d = run_one(agent, task, dataset, seed)
        if d:
            log(f"result {agent} {task} seed={seed} score={d.get('task_score')} outcome={d.get('outcome')}")
    summarize()
    log("done")


if __name__ == "__main__":
    main()
