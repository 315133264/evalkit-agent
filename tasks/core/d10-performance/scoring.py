"""D10 performance scoring: 5 core optimizations x 20 points, gated by build/test/normal flow."""

from __future__ import annotations


def score(ctx: dict) -> dict:
    checks = {check["id"]: check for check in ctx.get("checks", [])}
    gate = bool(checks.get("D10-0", {}).get("passed"))
    core_ids = [f"D10-{index}" for index in range(1, 6)]
    core = sum(1 for check_id in core_ids if checks.get(check_id, {}).get("passed"))

    if not gate:
        return {
            "task_score": 0,
            "task_pass": None,
            "state": "scored",
            "metrics": {"fixes_fixed": core, "fixes_total": 5, "bonus_fixed": 0, "bonus_total": 0},
            "notes": "build/test/no-regression gate failed",
        }

    return {
        "task_score": 20 * core,
        "task_pass": None,
        "state": "scored",
        "metrics": {"fixes_fixed": core, "fixes_total": 5, "bonus_fixed": 0, "bonus_total": 0},
    }
