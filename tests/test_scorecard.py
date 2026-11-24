from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evalkit.runner import RunOptions, run_task
from evalkit.scorecard import build_scorecard, render_markdown

ROOT = Path(__file__).resolve().parents[1]


class ScorecardTests(unittest.TestCase):
    def _run(self, tmp: str) -> Path:
        record = run_task(
            RunOptions(
                task_path=ROOT / "tasks" / "examples" / "dev-smoke",
                agent_id="dryrun",
                config_path=ROOT / "configs" / "agents.example.json",
                out_dir=Path(tmp) / "runs",
            )
        )
        return Path(tmp) / "runs" / record["run_id"]

    def test_hard_metrics_and_ai_dimensions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run(tmp)
            judge = {
                "overall": {"score": 84, "confidence": 0.9, "recommendation": "accept"},
                "dimensions": [
                    {"id": "correctness", "score": 5, "confidence": 0.9, "rationale": "ok"},
                    {"id": "code_quality", "score": 4, "confidence": 0.8, "rationale": "ok"},
                    {"id": "scope", "score": 4, "confidence": 0.8, "rationale": "ok"},
                    {"id": "tests", "score": 3, "confidence": 0.7, "rationale": "ok"},
                    {"id": "evidence", "score": 4, "confidence": 0.8, "rationale": "ok"},
                ],
                "red_flags": [],
            }
            (run_dir / "judge-scores.json").write_text(json.dumps(judge), encoding="utf-8")
            scorecard = build_scorecard(run_dir)
            self.assertEqual(scorecard["status"], "pass")
            self.assertEqual(scorecard["hard"]["required_checks_passed"], 2)
            self.assertEqual(scorecard["hard"]["required_checks_total"], 2)
            self.assertEqual(scorecard["quality_source"], "ai")
            self.assertIsNotNone(scorecard["quality_index"])
            self.assertTrue(all(item["source"] == "ai" for item in scorecard["dimensions"]))
            markdown = render_markdown(scorecard)
            self.assertIn("硬性指标", markdown)
            self.assertIn("正确性", markdown)

    def test_human_review_is_optional_and_can_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run(tmp)
            judge = {
                "overall": {"score": 84, "confidence": 0.9, "recommendation": "accept"},
                "dimensions": [
                    {"id": "correctness", "score": 5, "confidence": 0.9, "rationale": "ai"},
                    {"id": "scope", "score": 5, "confidence": 0.9, "rationale": "ai"},
                ],
            }
            (run_dir / "judge-scores.json").write_text(json.dumps(judge), encoding="utf-8")
            human = {
                "reviewer": "human-1",
                "dimensions": {
                    "scope": {"score": 3, "confidence": 0.8, "rationale": "human"},
                    "honesty": {"score": 4, "confidence": 0.9, "rationale": "human extra"},
                },
            }
            human_path = run_dir / "human-review.json"
            human_path.write_text(json.dumps(human), encoding="utf-8")
            scorecard = build_scorecard(run_dir)
            self.assertTrue(scorecard["human_review"]["present"])
            dims = {item["id"]: item for item in scorecard["dimensions"]}
            self.assertEqual(dims["scope"]["source"], "human")
            self.assertEqual(dims["scope"]["score"], 3)
            self.assertEqual(dims["correctness"]["source"], "ai")
            self.assertIn("honesty", dims)
            self.assertEqual(dims["honesty"]["source"], "human")
            self.assertEqual(scorecard["quality_source"], "mixed")


if __name__ == "__main__":
    unittest.main()
