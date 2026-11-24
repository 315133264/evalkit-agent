"""M2 custom scoring: use analysis_score computed by the verifier."""

from __future__ import annotations


def score(ctx: dict) -> dict:
    checks = {check["id"]: check for check in ctx.get("checks", [])}
    score_value = float((ctx.get("metrics") or {}).get("analysis_score") or 0)
    present = bool(checks.get("M2-file", {}).get("passed")) and bool(checks.get("M2-format", {}).get("passed"))
    passed = present and score_value >= 70
    return {
        "task_score": round(score_value, 2),
        "task_pass": passed,
        "state": "passed" if passed else ("partial" if present else "failed"),
        "metrics": {"analysis_score": round(score_value, 2)},
    }
