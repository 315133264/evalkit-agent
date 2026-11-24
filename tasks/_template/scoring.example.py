"""Optional custom scorer.

Enable it in task.json:

  "scoring": {
    "strategy": "custom",
    "custom_scorer": "scoring.example.py",
    "pass_rule": "none"
  }

The function receives a context dict:
  task, rubric, checks, metrics, media, items, manual_scores, meta

Return at least task_score. Optional keys:
  task_pass, state, critical_failures, breakdown, metrics, notes
"""

from __future__ import annotations


def score(ctx: dict) -> dict:
    checks = {check["id"]: check for check in ctx.get("checks", [])}

    # Example: count how many of six independent fixes passed.
    fixes = sum(
        1
        for index in range(1, 7)
        if checks.get(f"fix-{index}", {}).get("passed")
    )

    # Example: a gate item must pass before any partial score counts.
    gate_passed = bool(checks.get("gate", {}).get("passed"))
    if not gate_passed:
        return {
            "task_score": 0,
            "task_pass": None,
            "state": "scored",
            "metrics": {"fixes_fixed": fixes},
            "notes": "gate failed",
        }

    return {
        "task_score": 10 + 15 * fixes,
        "task_pass": None,
        "state": "scored",
        "metrics": {"fixes_fixed": fixes},
    }
