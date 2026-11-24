from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from evalkit.tiers import evaluate_tiers, write_tiers
from evalkit.util import read_json, write_json


CONFIG = {
    "tiers": [
        {"id": "T1", "name": "基础交付", "checks": [{"task": "d1", "pass": True}, {"task": "d3", "pass": True}]},
        {"id": "T2", "name": "维护修复", "checks": [{"task": "d2", "pass": True}, {"task": "d5", "pass": True}], "prerequisites": ["T1"]},
        {"id": "T3", "name": "生产加固", "checks": [{"task": "d8", "min_fixes": 6}], "prerequisites": ["T2"]},
        {"id": "T4", "name": "复杂系统审计", "checks": [{"task": "d9", "min_fixes": 6}], "prerequisites": ["T3"]},
        {"id": "T5", "name": "性能与稳定性", "checks": [{"task": "d10", "min_fixes": 4}], "prerequisites": ["T4"]},
    ]
}


def rec(task_id: str, *, passed=None, fixes=None):
    return {
        "candidate": "A",
        "config_id": "a",
        "task_id": task_id,
        "started_at": "2026-01-01T00:00:00+00:00",
        "task_pass": passed,
        "task_metrics": {"fixes_fixed": fixes} if fixes is not None else {},
    }


class TierTests(unittest.TestCase):
    def test_provisional_when_prerequisites_missing(self) -> None:
        records = [rec("d1", passed=True), rec("d8", fixes=6), rec("d9", fixes=6), rec("d10", fixes=4)]
        result = evaluate_tiers(records, CONFIG)
        tiers = result["candidates"][0]["tiers"]
        self.assertEqual(tiers["T1"]["status"], "not_met")
        self.assertEqual(tiers["T2"]["status"], "missing")
        self.assertEqual(tiers["T3"]["status"], "provisional")
        self.assertEqual(tiers["T5"]["status"], "provisional")
        self.assertIsNone(result["candidates"][0]["highest_confirmed"])
        self.assertEqual(result["candidates"][0]["highest_provisional"], "T5")

    def test_full_ladder_confirmed(self) -> None:
        records = [
            rec("d1", passed=True),
            rec("d3", passed=True),
            rec("d2", passed=True),
            rec("d5", passed=True),
            rec("d8", fixes=6),
            rec("d9", fixes=6),
            rec("d10", fixes=4),
        ]
        result = evaluate_tiers(records, CONFIG)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["tiers"]["T1"]["status"], "confirmed")
        self.assertEqual(candidate["tiers"]["T5"]["status"], "confirmed")
        self.assertEqual(candidate["highest_confirmed"], "T5")

    def test_job_tiers_use_every_scored_sample(self) -> None:
        records = [
            rec("d1", passed=False), rec("d1", passed=True), rec("d3", passed=True),
            rec("d8", fixes=6), rec("d8", fixes=7),
        ]
        plan = {"a": {"d1": 2, "d3": 1, "d8": 2}}
        result = evaluate_tiers(records, CONFIG, expected_samples=plan)
        tiers = result["candidates"][0]["tiers"]
        self.assertEqual(tiers["T1"]["status"], "not_met")
        check = tiers["T1"]["checks"][0]
        self.assertEqual((check["passed_samples"], check["samples"], check["expected_samples"]), (1, 2, 2))
        self.assertEqual(tiers["T3"]["status"], "provisional")
        self.assertEqual(result, evaluate_tiers(list(reversed(records)), CONFIG, expected_samples=plan))
        records[0]["task_pass"] = True
        candidate = evaluate_tiers(records, CONFIG, expected_samples=plan)["candidates"][0]
        self.assertEqual(candidate["highest_confirmed"], "T1")

    def test_directory_tiers_check_all_samples_of_the_latest_dataset(self) -> None:
        records = [
            {**rec("d1", passed=False), "dataset": "hard", "started_at": "2026-01-01", "seed": 41},
            {**rec("d1", passed=True), "started_at": "2026-01-02", "seed": 42},
            {**rec("d1", passed=True), "dataset": "hard", "started_at": "2026-01-03", "seed": 42},
            rec("d3", passed=True),
        ]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "config.json", CONFIG)
            result = write_tiers(records, root / "config.json", root)
            text = (root / "tiers.md").read_text(encoding="utf-8")
        tier = result["candidates"][0]["tiers"]["T1"]
        self.assertEqual(tier["status"], "not_met")
        repeated, single = tier["checks"]
        self.assertEqual((repeated["samples"], repeated["passed_samples"]), (2, 1))
        self.assertNotIn("expected_samples", repeated)
        self.assertNotIn("samples", single)
        self.assertNotIn("cohort", result)
        self.assertIn("| A | T1 | d1 | 2 | — | 1 |", text)

    def test_job_tiers_report_missing_samples_and_planned_candidates(self) -> None:
        records = [rec("d1", passed=True), rec("d3", passed=True)]
        plan = {"a": {"d1": 2, "d3": 1}, "b": {"d1": 2, "d3": 1}}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "config.json", CONFIG)
            cohort = {"job_ids": ["job_1", "job_2"]}
            result = write_tiers(records, root / "config.json", root, expected_samples=plan, cohort=cohort)
            self.assertEqual(result, read_json(root / "tiers.json"))
            self.assertEqual(result["cohort"], cohort)
            text = (root / "tiers.md").read_text(encoding="utf-8")
        partial, empty = result["candidates"]
        self.assertEqual(partial["tiers"]["T1"]["status"], "missing")
        self.assertEqual(partial["tiers"]["T1"]["checks"][0]["note"], "missing samples")
        self.assertEqual(empty["config_id"], "b")
        self.assertEqual(empty["tiers"]["T1"]["status"], "missing")
        self.assertIn("`job_1`、`job_2`", text)
        self.assertIn("| A | T1 | d1 | 1 | 2 | 1 |", text)
        self.assertIn("| b | T1 | d1 | 0 | 2 | 0 |", text)


if __name__ == "__main__":
    unittest.main()
