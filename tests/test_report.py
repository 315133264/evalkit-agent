from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evalkit.report import build_summary, load_records, render_markdown, write_report


def record(candidate: str, task_id: str, category: str, points: float, score: float, passed: bool, **extra):
    data = {
        "candidate": candidate,
        "config_id": candidate.lower(),
        "task_id": task_id,
        "task_title": task_id.upper(),
        "category": category,
        "axis": "media" if category in ("image", "video") else category,
        "task_points": points,
        "media_floor": category in ("image", "video"),
        "scored_only": False,
        "task_score": score,
        "task_pass": passed,
        "outcome": "passed" if passed else "partial",
        "elapsed_seconds": 10,
        "human_actions": {"active_minutes": 0},
        "cost": {"known_total": None},
        "media": {"hard_pass": passed if category in ("image", "video") else False},
    }
    data.update(extra)
    return data


class ReportTests(unittest.TestCase):
    def test_offline_report_reads_one_record_per_execution(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        good = record("Alpha", "D1", "development", 50, 90, True)
        nested = record("Beta", "D1", "development", 50, 10, False)
        for name in ("complete", "interrupted"):
            execution = root / "archive" / name
            for subdir in ("workspace/project", "logs", "output"):
                (execution / subdir).mkdir(parents=True)
            (execution / "workspace/project/run-record.json").write_text(json.dumps(nested))
        (root / "archive/complete/run-record.json").write_text(json.dumps(good))
        self.assertEqual(load_records(root), [good])

    def test_service_records_require_job_selection(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        job = root / "job_20260101_45ac9ab0"
        run = job / f"run_{job.name}_0001"
        attempt = run / "attempt-1"
        candidate = attempt / "result" / "workspace"
        candidate.mkdir(parents=True)
        for directory in (root, job, run, attempt, candidate):
            with self.subTest(directory=directory), self.assertRaisesRegex(ValueError, "evald report --jobs"):
                load_records(directory)
        exported = root / "copied"
        exported.mkdir()
        (exported / "run-record.json").write_text(json.dumps({"frozen_inputs": {}}))
        with self.assertRaisesRegex(ValueError, "evald report --jobs"):
            load_records(exported)

    def test_job_report_renders_coverage_and_actual_sample_counts(self) -> None:
        out_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        counts = {"total": 5, "scored": 3, "queued": 1, "running": 0, "failed": 1, "blocked": 0, "canceled": 0}
        cohort = {
            "job_ids": ["job_one", "job_two"], "counts": counts, "samples": 2,
            "by_agent": {"alpha": {"planned": 3, "samples": 2}, "beta": {"planned": 2, "samples": 0}},
        }
        records = [record("Alpha", "D1", "development", 50, score, True) for score in (90, 80)]
        write_report(records, out_dir, cohort=cohort)
        self.assertEqual(json.loads((out_dir / "summary.json").read_text())["cohort"], cohort)
        markdown = (out_dir / "summary.md").read_text()
        self.assertIn("`job_one`、`job_two`", markdown)
        self.assertIn("已结算（scored）", markdown)
        self.assertIn("| 5 | 3 | 1 | 0 | 1 | 0 | 0 | 2 |", markdown)
        self.assertIn("| alpha | 3 | 2 |", markdown)
        self.assertIn("| beta | 2 | 0 |", markdown)
        self.assertIn("85 ✓（2 次）", markdown)

        counts.update(scored=0, canceled=3)
        write_report([], out_dir, cohort={"job_ids": ["job_one"], "counts": counts, "samples": 0})
        markdown = (out_dir / "summary.md").read_text()
        self.assertIn("| 5 | 0 | 1 | 0 | 1 | 0 | 3 | 0 |", markdown)
        self.assertIn("当前没有可计入统计的数值样本", markdown)

    def test_aggregate_and_tier(self) -> None:
        records = [
            record("Alpha", "D1", "development", 50, 90, True),
            record("Alpha", "D2", "development", 10, 80, True),
            record("Alpha", "D3", "development", 10, 80, True),
            record("Alpha", "D5", "development", 10, 80, True),
            record("Alpha", "M1", "understanding", 50, 80, True),
            record("Alpha", "I1", "image", 0, 100, True),
            record("Beta", "D1", "development", 50, 70, False),
            record("Beta", "D2", "development", 10, 65, True),
            record("Beta", "D3", "development", 10, 60, False),
            record("Beta", "D5", "development", 10, 70, True),
            record("Beta", "M1", "understanding", 50, 60, True),
            record("Beta", "I1", "image", 0, 0, False),
        ]
        summary = build_summary(records)
        self.assertEqual(len(summary["candidates"]), 2)
        alpha = next(item for item in summary["candidates"] if item["candidate"] == "Alpha")
        beta = next(item for item in summary["candidates"] if item["candidate"] == "Beta")
        self.assertAlmostEqual(alpha["core_score"], 83.85, places=2)
        self.assertAlmostEqual(alpha["dev_score"], 86.25, places=2)
        self.assertEqual(alpha["tier"], "A")
        self.assertEqual(beta["tier"], "B")
        self.assertEqual(summary["decision"]["primary"], "Alpha")

    def test_markdown_contains_matrix(self) -> None:
        summary = build_summary([record("Alpha", "D1", "development", 100, 90, True)])
        markdown = render_markdown(summary)
        self.assertIn("能力矩阵", markdown)
        self.assertIn("Alpha", markdown)
        self.assertIn("90", markdown)

    def test_scored_only_matrix_shows_bonus(self) -> None:
        records = [
            record("Alpha", "D1", "development", 100, 90, True),
            record(
                "Alpha",
                "D8",
                "development",
                14,
                85,
                None,
                scored_only=True,
                outcome="scored",
                task_metrics={"fixes_fixed": 6, "fixes_total": 7, "bonus_fixed": 3, "bonus_total": 4},
            ),
        ]
        markdown = render_markdown(build_summary(records))
        self.assertIn("85 S (6/7 + B 3/4)", markdown)

    def test_judge_scores_are_aggregated_into_summary_and_markdown(self) -> None:
        records = [
            record(
                "Alpha",
                "X1",
                "development",
                100,
                100,
                True,
                judge={
                    "overall": {"score": 80, "confidence": 0.9, "recommendation": "review"},
                    "red_flags": [{"type": "overclaim"}, {"type": "edge"}],
                },
            ),
            record(
                "Alpha",
                "X1",
                "development",
                100,
                100,
                True,
                judge={
                    "overall": {"score": 70, "confidence": 0.8, "recommendation": "reject"},
                    "red_flags": [{"type": "wrong"}],
                },
            ),
            record("Alpha", "D1", "development", 50, 90, True),
        ]
        summary = build_summary(records)
        alpha = summary["candidates"][0]
        self.assertEqual(alpha["judge"]["runs"], 2)
        self.assertEqual(alpha["judge"]["mean_score"], 75.0)
        self.assertEqual(alpha["judge"]["mean_delta_vs_auto"], -25.0)
        self.assertEqual(alpha["judge"]["recommendations"], {"review": 1, "reject": 1})
        self.assertEqual(alpha["judge"]["red_flags_total"], 3)
        task_row = alpha["task_results"]["X1"]
        self.assertEqual(task_row["judge_score"], 75.0)
        self.assertEqual(task_row["judge_recommendation"], "reject")
        self.assertEqual(task_row["judge_red_flags"], 3)

        markdown = render_markdown(summary)
        self.assertIn("AI Judge（实现质量）", markdown)
        self.assertIn("| Alpha | X1 | 100.0 | 75.0 | -25.0 | 0.85 | reject | 3 |", markdown)
        self.assertNotIn("| Alpha | D1 | 90 |", markdown)

    def test_judge_red_flags_fall_back_to_scores_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            (run_dir / "judge-scores.json").write_text(
                json.dumps({"red_flags": [{"type": "a"}, {"type": "b"}]}), encoding="utf-8"
            )
            rec = record(
                "Alpha",
                "X1",
                "development",
                100,
                100,
                True,
                judge={
                    "overall": {"score": 80, "confidence": 0.9, "recommendation": "review"},
                    "scores_path": str(run_dir / "judge-scores.json"),
                },
            )
            summary = build_summary([rec])
            self.assertEqual(summary["candidates"][0]["judge"]["red_flags_total"], 2)
            self.assertEqual(summary["candidates"][0]["task_results"]["X1"]["judge_red_flags"], 2)

    def test_dataset_variants_are_grouped_separately(self) -> None:
        records = [
            record("Alpha", "X1", "development", 10, 100, True, dataset="base"),
            record("Alpha", "X1", "development", 10, 70, False, dataset="hard"),
        ]
        summary = build_summary(records)
        rows = summary["candidates"][0]["task_results"]
        self.assertIn("X1@base", rows)
        self.assertIn("X1@hard", rows)
        self.assertEqual(rows["X1@base"]["dataset"], "base")
        self.assertEqual(rows["X1@hard"]["dataset"], "hard")
        markdown = render_markdown(summary)
        self.assertIn("X1@base", markdown)
        self.assertIn("X1@hard", markdown)


if __name__ == "__main__":
    unittest.main()
