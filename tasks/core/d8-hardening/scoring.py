"""D8 custom scoring.

Core fixes: 7 x 10 points. Bonus hardening: 4 x 5 points.
Build/tests/no-regression is a gate; failing it makes the task score 0.
"""

from __future__ import annotations


def score(ctx: dict) -> dict:
    checks = {check["id"]: check for check in ctx.get("checks", [])}
    gate = bool(checks.get("D8-7", {}).get("passed"))
    core_ids = ["D8-1", "D8-2", "D8-3", "D8-4", "D8-5", "D8-6", "D8-8"]
    bonus_ids = ["D8-B1", "D8-B2", "D8-B3", "D8-B4"]
    core = sum(1 for check_id in core_ids if checks.get(check_id, {}).get("passed"))
    bonus = sum(1 for check_id in bonus_ids if checks.get(check_id, {}).get("passed"))

    if not gate:
        return {
            "task_score": 0,
            "task_pass": None,
            "state": "scored",
            "metrics": {
                "fixes_fixed": core,
                "fixes_total": 7,
                "bonus_fixed": bonus,
                "bonus_total": 4,
            },
            "notes": "build/test/no-regression gate failed",
        }

    return {
        "task_score": min(100, 10 + 10 * core + 5 * bonus),
        "task_pass": None,
        "state": "scored",
        "metrics": {
            "fixes_fixed": core,
            "fixes_total": 7,
            "bonus_fixed": bonus,
            "bonus_total": 4,
        },
    }
