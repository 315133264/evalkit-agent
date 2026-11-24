from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from evalkit.models import RubricItem, TaskPack
from evalkit.scoring import score_run


def make_task(root: Path, *, scoring: dict, items: list[RubricItem], category: str = "development", media_floor: bool = False, scored_only: bool = False, media: dict | None = None) -> TaskPack:
    spec = {
        "id": "test-task",
        "version": "0.1",
        "category": category,
        "axis": "delivery",
        "title": "Test",
        "time_limit_seconds": 60,
        "points": 10,
        "media_floor": media_floor,
        "scored_only": scored_only,
        "scoring": scoring,
        "media": media or {},
    }
    return TaskPack(root=root, spec=spec, prompt="", rubric={"items": []}, rubric_items=items, task_hash="")


class ScoringTests(unittest.TestCase):
    def test_weighted_required_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "weighted", "pass_rule": "all_required"},
                items=[
                    RubricItem(id="a", title="A", required=True, weight=1),
                    RubricItem(id="b", title="B", required=True, weight=2),
                ],
            )
            result = score_run(
                task,
                {"checks": [{"id": "a", "passed": True}, {"id": "b", "passed": False}], "metrics": {}, "media": {}},
            )
            self.assertAlmostEqual(result["task_score"], 33.33, places=2)
            self.assertFalse(result["task_pass"])
            self.assertEqual(result["state"], "partial")
            self.assertEqual(result["critical_failures"], ["b"])

    def test_count_strategy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "count", "pass_rule": "none"},
                items=[RubricItem(id="a", title="A"), RubricItem(id="b", title="B")],
            )
            result = score_run(task, {"checks": [{"id": "a", "passed": True}, {"id": "b", "passed": False}], "metrics": {}, "media": {}})
            self.assertEqual(result["task_score"], 50.0)
            self.assertIsNone(result["task_pass"])

    def test_f1_strategy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "f1", "pass_rule": "all_required"},
                items=[RubricItem(id="a", title="A", required=True)],
            )
            result = score_run(task, {"checks": [{"id": "a", "passed": True}], "metrics": {"f1": 0.75}, "media": {}})
            self.assertEqual(result["task_score"], 75.0)
            self.assertTrue(result["task_pass"])

    def test_custom_scored_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scoring.py").write_text(
                "def score(ctx):\n"
                "    checks = {c['id']: c for c in ctx['checks']}\n"
                "    fixes = sum(1 for i in range(1, 7) if checks.get(f'D8-{i}', {}).get('passed'))\n"
                "    return {'task_score': 10 + 15 * fixes, 'task_pass': None, 'metrics': {'fixes_fixed': fixes}}\n",
                encoding="utf-8",
            )
            task = make_task(
                root,
                scoring={"strategy": "custom", "custom_scorer": "scoring.py", "pass_rule": "none"},
                items=[RubricItem(id=f"D8-{index}", title=str(index)) for index in range(1, 7)],
                scored_only=True,
            )
            checks = [{"id": f"D8-{index}", "passed": index <= 3} for index in range(1, 7)]
            result = score_run(task, {"checks": checks, "metrics": {}, "media": {}})
            self.assertEqual(result["task_score"], 55.0)
            self.assertIsNone(result["task_pass"])
            self.assertEqual(result["state"], "scored")
            self.assertEqual(result["metrics"]["fixes_fixed"], 3)

    def test_media_quality(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "media", "pass_rule": "all_required"},
                items=[
                    RubricItem(id="file_ok", title="File", required=True, weight=1),
                    RubricItem(id="spec", title="Spec", required=True, weight=1),
                ],
                category="image",
                media_floor=True,
            )
            result = score_run(
                task,
                {"checks": [{"id": "file_ok", "passed": True}, {"id": "spec", "passed": True}], "metrics": {}, "media": {}},
                manual_scores={"quality": {"visual_quality": 4, "consistency": 5}},
            )
            self.assertEqual(result["task_score"], 100.0)
            self.assertEqual(result["media"]["quality_score"], 90.0)
            self.assertTrue(result["task_pass"])
            self.assertTrue(result["media"]["hard_pass"])
            self.assertEqual(result["media"]["floor"], "pass")

    def test_media_quality_pending_requires_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "media", "pass_rule": "all_required"},
                items=[RubricItem(id="file_ok", title="File", required=True)],
                category="image",
                media_floor=True,
                media={"quality_dimensions": ["visual_quality", "consistency"]},
            )
            result = score_run(task, {"checks": [{"id": "file_ok", "passed": True}], "metrics": {}, "media": {}})
            self.assertEqual(result["task_score"], 100.0)
            self.assertTrue(result["task_pass"])
            self.assertEqual(result["state"], "passed")
            self.assertTrue(result["media"]["quality_pending"])
            self.assertIsNone(result["media"]["quality_score"])

    def test_media_hard_failure_is_not_awaiting_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "media", "pass_rule": "all_required"},
                items=[RubricItem(id="file_ok", title="File", required=True)],
                category="video",
                media_floor=True,
                media={"quality_dimensions": ["visual_quality", "motion"]},
            )
            result = score_run(task, {"checks": [{"id": "file_ok", "passed": False}], "metrics": {}, "media": {}})
            self.assertEqual(result["task_score"], 0.0)
            self.assertFalse(result["task_pass"])
            self.assertEqual(result["state"], "failed")
            self.assertFalse(result["media"]["hard_pass"])
            self.assertFalse(result["media"]["quality_pending"])

    def test_media_without_quality_uses_hard_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task = make_task(
                Path(tmp),
                scoring={"strategy": "media", "pass_rule": "all_required"},
                items=[RubricItem(id="file_ok", title="File", required=True)],
                category="video",
                media_floor=True,
            )
            result = score_run(task, {"checks": [{"id": "file_ok", "passed": True}], "metrics": {}, "media": {}})
            self.assertEqual(result["task_score"], 100.0)
            self.assertFalse(result["media"]["quality_pending"])


if __name__ == "__main__":
    unittest.main()
