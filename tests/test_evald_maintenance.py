from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evald.config import ServiceConfig
from evald.logging import setup_logging
from evald.maintenance import backup, doctor_report, prune, storage_stats
from evald.models import JobCreate, RunState
from evald.service import EvaldService

ROOT = Path(__file__).resolve().parents[1]


class MaintenanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.config = ServiceConfig(
            root=ROOT,
            db_path=self.tmp_path / "var" / "evald.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
            worker={"out_dir": str(self.tmp_path / "runs-service")},
            logging={"dir": str(self.tmp_path / "logs"), "max_bytes": 1024, "backup_count": 2},
            calibration_dir=self.tmp_path / "calibration",
        )
        self.service = EvaldService(self.config)
        self.service.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_completed_job(self):
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.claim_next_run("w")
        run_dir = self.tmp_path / "runs-service" / job.id / run.id / "fake-run"
        run_dir.mkdir(parents=True)
        (run_dir / "workspace").mkdir()
        (run_dir / "workspace" / "big.bin").write_bytes(b"x" * 2048)
        (run_dir / "output").mkdir()
        (run_dir / "output" / "out.png").write_bytes(b"y" * 1024)
        (run_dir / "logs").mkdir()
        (run_dir / "logs" / "worker.log").write_text("log", encoding="utf-8")
        (run_dir / "run-record.json").write_text("{}", encoding="utf-8")
        (run_dir / "score.json").write_text("{}", encoding="utf-8")
        run = self.service.transition_run(
            run.id, RunState.SCORED, run_dir=str(run_dir), score=100.0, outcome="passed"
        )
        return job, run, run_dir

    def test_backup(self) -> None:
        job, _, _ = self.make_completed_job()
        labels = self.tmp_path / "calibration" / "labels"
        labels.mkdir(parents=True)
        (labels / "cal-a.json").write_text('{"overall": 90}', encoding="utf-8")
        (self.tmp_path / "calibration" / "manifest.json").write_text('{"packets": []}', encoding="utf-8")
        result = backup(self.config)
        target = Path(result["path"])
        self.assertTrue((target / "evald.db").is_file())
        self.assertTrue((target / "manifests" / f"{job.id}.json").is_file())
        inputs = target / "manifests" / "inputs" / job.id
        self.assertTrue((inputs / "agents.json").is_file())
        for digest in job.manifest.tasks.values():
            self.assertTrue((inputs / "tasks" / digest / "task.json").is_file())
        self.assertTrue((target / "calibration-labels" / "cal-a.json").is_file())
        self.assertTrue((target / "calibration-manifest.json").is_file())
        self.assertTrue((target / "backup.json").is_file())
        self.assertEqual(result["jobs"], 1)
        self.assertGreater(result["bytes"], 0)

    def test_prune_dry_run_and_apply(self) -> None:
        _, _, run_dir = self.make_completed_job()
        dry = prune(self.config, keep_jobs=0, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["pruned_jobs"], 1)
        self.assertGreater(dry["bytes_freed"], 0)
        self.assertTrue((run_dir / "workspace").is_dir())

        applied = prune(self.config, keep_jobs=0, dry_run=False)
        self.assertFalse(applied["dry_run"])
        self.assertEqual(applied["pruned_jobs"], 1)
        self.assertFalse((run_dir / "workspace").exists())
        self.assertFalse((run_dir / "logs").exists())
        self.assertTrue((run_dir / "output").is_dir())
        self.assertTrue((run_dir / "run-record.json").is_file())
        self.assertTrue((run_dir / "score.json").is_file())

    def test_prune_purge_output(self) -> None:
        _, _, run_dir = self.make_completed_job()
        prune(self.config, keep_jobs=0, dry_run=False, purge_output=True)
        self.assertFalse((run_dir / "output").exists())
        self.assertTrue((run_dir / "run-record.json").is_file())

    def test_doctor_detects_missing_and_orphan(self) -> None:
        _, run, _ = self.make_completed_job()
        # Point the run at a directory that does not exist.
        import sqlite3

        conn = sqlite3.connect(self.config.db_path)
        conn.execute("UPDATE runs SET run_dir = ? WHERE id = ?", (str(self.tmp_path / "missing"), run.id))
        conn.commit()
        conn.close()
        orphan = self.tmp_path / "runs-service" / "orphan-job"
        orphan.mkdir(parents=True)
        report = doctor_report(self.config)
        self.assertEqual(report["missing_runs"], 1)
        self.assertGreaterEqual(report["orphan_job_dirs"], 1)
        self.assertTrue(any("missing" in item or "orphan" in item for item in report["warnings"]))
        cached = storage_stats(self.config)
        self.assertEqual(cached["runs"], report["runs"])

    def test_logging_redaction(self) -> None:
        logger = logging.Logger("redaction-test")
        with patch.object(logging, "getLogger", return_value=logger):
            path = setup_logging(self.config, console=False)
        for handler in logger.handlers:
            self.addCleanup(handler.close)
        logger.info("token=super-secret Authorization: Bearer abc.def")
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("super-secret", text)
        self.assertNotIn("abc.def", text)
        self.assertNotIn("token=super-secret", text)


if __name__ == "__main__":
    unittest.main()
