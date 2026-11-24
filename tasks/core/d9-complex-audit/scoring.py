"""D9 custom scoring.

Core fixes: 7 x 10 points. Bonus hardening: 4 x 5 points.
Build/tests/no-regression is a gate.
"""

from __future__ import annotations


def score(ctx: dict) -> dict:
    checks = {check["id"]: check for check in ctx.get("checks", [])}
    gate = bool(checks.get("D9-0", {}).get("passed"))
    core_ids = [f"D9-{index}" for index in range(1, 8)]
    bonus_ids = [f"D9-B{index}" for index in range(1, 5)]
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
