#!/usr/bin/env python3
"""Finish Kimi hard after the ZCode hard suite, retrying quota errors per task.

The 5-hour usage limit aborts a suite run, so run tasks individually and keep
already-valid results. Service/auth errors are archived and retried; genuine
task failures/timeouts are kept as standard results.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs-v1" / "kimi-hard"
ARCHIVE = ROOT / "archives" / "invalid-v1-20261120"
LOG = Path("/tmp/opencode/v1-kimi-hard-retry.log")

TASKS = [
    "x1-bug-scope",
    "web1-feed",
    "fin1-recon",
    "sec1-audit",
    "x5-cache-opt",
    "x2-open-opt",
    "x3-perf-opt",
    "x4-arch-opt",
    "d8-hardening",
    "d10-performance",
    "d9-complex-audit",
    "d11-orders",
    "d12-import",
]
RETRYABLE = {"service_error", "agent_error", "error"}


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%F %T")
    line = f"[kimi-hard {stamp}] {msg}"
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


def records(task: str) -> list[Path]:
    return sorted(
        OUT.glob(f"{task}-kimi-*/run-record.json"),
        key=lambda p: p.stat().st_mtime,
    )


def outcome(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("outcome") or "")
    except Exception:
        return ""


def archive_dir(run_dir: Path, reason: str) -> None:
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    target = ARCHIVE / run_dir.name
    if target.exists():
        target = ARCHIVE / f"{run_dir.name}-{int(time.time())}"
    shutil.move(str(run_dir), str(target))
    log(f"archived {run_dir.name} ({reason})")


def clean_invalid(task: str) -> None:
    for rec in records(task):
        oc = outcome(rec)
        if oc in RETRYABLE:
            archive_dir(rec.parent, f"outcome={oc}")
    for run_dir in OUT.glob(f"{task}-kimi-*"):
        if not (run_dir / "run-record.json").exists():
            # An interrupted run without a record cannot be scored.
            if run_dir.is_dir():
                archive_dir(run_dir, "missing run-record")


def valid(task: str) -> bool:
    for rec in records(task):
        if outcome(rec) not in RETRYABLE:
            return True
    return False


def run_task(task: str) -> None:
    cmd = [
        "python3", "-m", "evalkit", "run",
        "--task", task,
        "--dataset", "hard",
        "--agent", "kimi",
        "--config", "configs/agents.json",
        "--out", "runs-v1/kimi-hard",
        "--seed", "42",
        "--prune",
    ]
    log("run " + " ".join(cmd))
    proc = subprocess.run(cmd, cwd=ROOT, check=False)
    log(f"{task} exit={proc.returncode}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    log("waiting for ZCode hard to start")
    for _ in range(180):
        if (ROOT / "runs-v1" / "zcode-hard").exists():
            break
        time.sleep(60)
    else:
        log("ZCode hard never started; aborting")
        return

    log("waiting for ZCode hard to finish")
    for _ in range(600):
        if not pgrep("evalkit run-suite.*runs-v1/zcode-hard"):
            break
        time.sleep(60)
    else:
        log("ZCode hard still running after 10h; aborting")
        return
    log("ZCode hard finished; starting Kimi hard")

    for task in TASKS:
        clean_invalid(task)
        if valid(task):
            log(f"skip {task} (already valid)")
            continue

        for attempt in range(1, 25):
            run_task(task)
            recs = records(task)
            if recs and outcome(recs[-1]) not in RETRYABLE:
                log(f"done {task} outcome={outcome(recs[-1])}")
                break
            if recs:
                log(f"retryable {task} outcome={outcome(recs[-1])}")
                archive_dir(recs[-1].parent, f"outcome={outcome(recs[-1])}")
            else:
                log(f"no record for {task} attempt={attempt}")
            log("sleeping 1800s for quota reset")
            time.sleep(1800)
        else:
            log(f"giving up on {task} after 24 attempts")
            return

    log("all Kimi hard tasks have a standard result")


if __name__ == "__main__":
    main()
