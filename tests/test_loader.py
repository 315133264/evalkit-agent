from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from evalkit.loader import TaskValidationError, find_task, list_task_paths, load_task, validate_suites, validate_tasks

ROOT = Path(__file__).resolve().parents[1]


class LoaderTests(unittest.TestCase):
    def test_examples_load(self) -> None:
        for task_id in ("dev-smoke", "image-smoke", "video-smoke"):
            task = load_task(find_task(ROOT / "tasks", task_id))
            self.assertEqual(task.id, task_id)
            self.assertTrue(task.prompt)
            self.assertTrue(task.rubric_items)
            self.assertEqual(len(task.task_hash), 64)

    def test_template_is_skipped(self) -> None:
        ids = [load_task(path).id for path in list_task_paths(ROOT / "tasks")]
        self.assertNotIn("replace-me", ids)
        self.assertIn("dev-smoke", ids)

    def test_missing_prompt_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "broken"
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", target)
            (target / "prompt.md").unlink()
            with self.assertRaises(TaskValidationError):
                load_task(target)

    def test_duplicate_ids_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tasks = Path(tmp) / "tasks"
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", tasks / "a")
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", tasks / "b")
            with self.assertRaises(ValueError):
                find_task(tasks, "dev-smoke")

    def test_validate_reports_ok(self) -> None:
        results = validate_tasks(ROOT / "tasks")
        self.assertTrue(results)
        self.assertTrue(all(not errors for _, errors in results))

    def test_suites_are_valid(self) -> None:
        results = validate_suites(ROOT / "suites", ROOT / "tasks")
        self.assertTrue(results)
        self.assertTrue(all(not errors for _, errors in results))

    def test_suite_unknown_task_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            suites = Path(tmp) / "suites"
            suites.mkdir()
            (suites / "bad.json").write_text(json.dumps({"id": "bad", "tasks": ["not-a-task"]}), encoding="utf-8")
            results = validate_suites(suites, ROOT / "tasks")
            self.assertTrue(results[0][1])
            self.assertIn("unknown task id", results[0][1][0])

    def test_dataset_with_missing_fixtures_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "with-dataset"
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", target)
            spec = json.loads((target / "task.json").read_text(encoding="utf-8"))
            spec["datasets"] = {"hard": {"fixtures_dir": "fixtures-missing"}}
            (target / "task.json").write_text(json.dumps(spec), encoding="utf-8")
            with self.assertRaises(TaskValidationError):
                load_task(target)

    def test_dataset_with_unknown_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "with-dataset"
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", target)
            spec = json.loads((target / "task.json").read_text(encoding="utf-8"))
            spec["datasets"] = {"hard": {"fixtures_dir": "fixtures", "verification": {}}}
            (target / "task.json").write_text(json.dumps(spec), encoding="utf-8")
            with self.assertRaises(TaskValidationError):
                load_task(target)


if __name__ == "__main__":
    unittest.main()
