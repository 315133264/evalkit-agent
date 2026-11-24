#!/usr/bin/env python3
"""Judge and regenerate reports after the Kimi/ZCode hard suites finish."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = Path("/tmp/opencode/v1-finalize-hard.log")
HARD_ROOTS = ["runs-v1/zcode-hard", "runs-v1/kimi-hard"]
ALL_ROOTS = [
    "runs-v1/codex-core",
    "runs-v1/codex-hard",
    "runs-v1/grok-core",
    "runs-v1/grok-hard",
    "runs-v1/zcode-core",
    "runs-v1/zcode-hard",
    "runs-v1/kimi-core-2.6.3",
    "runs-v1/kimi-hard",
]
RETRYABLE = {"service_error", "agent_error", "error"}


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%F %T")
    line = f"[finalize {stamp}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def pgrep(pattern: str) -> bool:
    return subprocess.run(
        ["pgrep", "-f", pattern],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0


def outcome(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("outcome") or "")
    except Exception:
        return ""


def archive(run_dir: Path, reason: str) -> None:
    dest = ROOT / "archives" / "invalid-v1-20261120" / run_dir.name
    if dest.exists():
        dest = dest.with_name(f"{dest.name}-{int(time.time())}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(run_dir), str(dest))
    log(f"archived {run_dir.name} ({reason})")


def judge_root(root: str) -> None:
    for run in sorted((ROOT / root).glob("*")):
        rec = run / "run-record.json"
        if not rec.exists():
            continue
        oc = outcome(rec)
        if oc in RETRYABLE:
            archive(run, f"outcome={oc}")
            continue
        if (run / "judge-scores.json").exists() and (run / "scorecard.json").exists():
            continue
        log(f"judge {run.name}")
        for attempt in range(1, 4):
            p = subprocess.run(
                ["python3", "-m", "evalkit", "judge", "run", "--run", str(run),
                 "--config", "configs/judge.example.json"],
                cwd=ROOT, check=False,
            )
            if p.returncode == 0:
                break
            log(f"judge failed {run.name} attempt={attempt} exit={p.returncode}")
            time.sleep(60)
        subprocess.run(
            ["python3", "-m", "evalkit", "scorecard", "--run", str(run), "--out", str(run)],
            cwd=ROOT, check=False,
        )


def build_standard_set(base: Path, judged: bool) -> int:
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    count = 0
    for root in ALL_ROOTS:
        for run in (ROOT / root).glob("*"):
            rec = run / "run-record.json"
            if not rec.exists():
                continue
            if outcome(rec) in RETRYABLE:
                continue
            name = f"{root.replace('/', '-')}-{run.name}"
            dest = base / name
            dest.mkdir(parents=True)
            shutil.copy2(rec, dest / "run-record.json")
            if judged:
                js = run / "judge-scores.json"
                if not js.exists():
                    continue
                shutil.copy2(js, dest / "judge-scores.json")
            count += 1
    return count


def main() -> None:
    log("waiting for ZCode hard to start and finish")
    for _ in range(180):
        if (ROOT / "runs-v1/zcode-hard").exists():
            break
        time.sleep(60)
    while pgrep("evalkit run-suite.*runs-v1/zcode-hard"):
        time.sleep(60)

    log("waiting for Kimi hard retry to finish")
    for _ in range(960):
        if not pgrep("v1_kimi_hard_retry.py"):
            break
        time.sleep(60)
    else:
        log("Kimi retry still running after 16h; continuing with current results")

    log("judging hard runs")
    for root in HARD_ROOTS:
        judge_root(root)

    log("building standard run set")
    runs = build_standard_set(Path("/tmp/v1-final-runs2"), judged=False)
    judged = build_standard_set(Path("/tmp/v1-final-judged2"), judged=True)
    log(f"standard runs={runs} judged={judged}")

    log("regenerating final report/tiers")
    if (ROOT / "reports/v1/final").exists():
        backup = ROOT / "reports/v1/final-4x9-baseline"
        if not backup.exists():
            shutil.copytree(ROOT / "reports/v1/final", backup)
    subprocess.run(
        ["python3", "-m", "evalkit", "report", "--runs", "/tmp/v1-final-runs2",
         "--out", "reports/v1/final", "--title", "四家 V1 标准首轮（全量 22 题，2026-11-20）"],
        cwd=ROOT, check=False,
    )
    subprocess.run(
        ["python3", "-m", "evalkit", "tiers", "--runs", "/tmp/v1-final-runs2",
         "--config", "configs/tiers.json", "--out", "reports/v1/final/tiers"],
        cwd=ROOT, check=False,
    )
    subprocess.run(
        ["python3", "-m", "evalkit", "judge", "report", "--runs", "/tmp/v1-final-judged2",
         "--out", "reports/v1/ai-review"],
        cwd=ROOT, check=False,
    )
    log("done")


if __name__ == "__main__":
    main()
