from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evald.config import ServiceConfig
from evald.models import JobCreate, RunState
from evald.service import EvaldService
from evald.worker import Worker, WorkerConfig
from evalkit.util import read_json, write_json


ROOT = Path(__file__).resolve().parents[1]


class JobReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        python_path = os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH"))))
        self.enterContext(patch.dict(os.environ, PYTHONPATH=python_path))
        task = self.root / "tasks/dev-smoke"
        shutil.copytree(ROOT / "tasks/examples/dev-smoke", task)
        spec = read_json(task / "task.json")
        write_json(task / "task.json", {**spec, "datasets": {"hard": {}}})
        write_json(self.root / "suites/one.json", {"id": "one", "tasks": ["dev-smoke"]})
        write_json(self.root / "agents.json", {"agents": {"a": {"builtin": "dryrun"}}})
        write_json(self.root / "tiers.json", {"tiers": [{
            "id": "T1", "name": "Smoke", "checks": [{"task": "dev-smoke", "pass": True}],
        }]})
        self.config_file = self.root / "service.json"
        write_json(self.config_file, {
            "agents_config": "agents.json", "tiers_config": "tiers.json",
            "worker": {"postprocess": False, "scorecard": False, "timeout_seconds": 30},
        })
        config = ServiceConfig.from_file(self.config_file)
        self.service = EvaldService(config)
        self.service.init()
        self.worker = Worker(self.service, WorkerConfig.from_service(config))
        self.out = self.root / "report"

    def report(self, *job_ids: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "evald", "report", "--jobs", ",".join(job_ids),
             "--out", str(self.out), "--config", str(self.config_file)],
            cwd=self.root, capture_output=True, text=True, timeout=30,
        )

    def test_report_uses_winning_attempts_and_all_planned_repeats(self) -> None:
        first, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], seeds=[11, 12], repeats=2))
        lost = self.service.claim_next_run()
        self.service.transition_run(lost.id, RunState.FAILED, attempt=lost.attempts)
        self.service.retry_run(lost.id)
        # A separate job can legitimately schedule the same seed and repeat again.
        second, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], seeds=[11]))
        self.assertEqual([result.state for result in self.worker.run_drain()], ["scored"] * 5)
        winner = self.service.get_run(lost.id)
        self.assertEqual(winner.attempts, 2)
        run_dir = self.root / winner.run_dir
        decoy = {**read_json(run_dir / "run-record.json"), "task_pass": False, "task_score": 0}
        write_json(run_dir.parents[1] / "attempt-1/old/run-record.json", decoy)
        write_json(run_dir / "workspace/nested/run-record.json", decoy)

        proc = self.report(first.id, second.id, first.id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = read_json(self.out / "summary.json")
        self.assertCountEqual(summary["cohort"]["job_ids"], [first.id, second.id])
        self.assertEqual(summary["cohort"]["counts"]["scored"], 5)
        self.assertEqual(summary["cohort"]["samples"], 5)
        [candidate] = summary["candidates"]
        task = candidate["task_results"]["dev-smoke"]
        self.assertEqual((task["runs"], task["pass_count"], task["mean_score"]), (5, 5, 100))
        tiers = read_json(self.out / "tiers.json")
        self.assertEqual(tiers["cohort"], summary["cohort"])
        [graded] = tiers["candidates"]
        tier = graded["tiers"]["T1"]
        self.assertEqual(tier["status"], "confirmed")
        [check] = tier["checks"]
        self.assertEqual((check["samples"], check["expected_samples"], check["passed_samples"]), (5, 5, 5))
        for name in ("summary.md", "tiers.md"):
            self.assertIn("dev-smoke", (self.out / name).read_text(encoding="utf-8"))

    def test_zero_score_counts_in_the_mean_and_tier(self) -> None:
        agent_code = (
            "import os\nfrom pathlib import Path\n"
            "if os.environ['EVALKIT_SEED'] == '1':\n"
            "    Path('hello.txt').write_text('hello eval')"
        )
        write_json(self.root / "agents.json", {"agents": {"a": {"command": [sys.executable, "-c", agent_code]}}})
        job, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], seeds=[1, 2]))
        self.assertCountEqual([r.score for r in self.worker.run_drain()], [0, 100])
        proc = self.report(job.id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        [summary] = read_json(self.out / "summary.json")["candidates"]
        task = summary["task_results"]["dev-smoke"]
        self.assertEqual((task["runs"], task["pass_count"], task["mean_score"]), (2, 1, 50))
        [candidate] = read_json(self.out / "tiers.json")["candidates"]
        tier = candidate["tiers"]["T1"]
        self.assertEqual(tier["status"], "not_met")
        [check] = tier["checks"]
        self.assertEqual((check["samples"], check["expected_samples"], check["passed_samples"]), (2, 2, 1))

    def test_no_numeric_scores_still_reports_completion_and_missing_tier_evidence(self) -> None:
        write_json(self.root / "agents.json", {"agents": {"a": {"builtin": "manual"}}})
        job, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], seeds=[1, 2, 3, 4, 5]))
        pending_review = self.worker.run_once()
        self.assertEqual(
            (pending_review.state, pending_review.outcome, pending_review.score), ("scored", "awaiting_review", None),
        )
        failed, blocked, canceled, _queued = self.service.list_runs(job_id=job.id, state=RunState.QUEUED)
        self.service.transition_run(failed.id, RunState.RUNNING)
        self.service.transition_run(failed.id, RunState.FAILED, run_dir="failed-attempt", score=99)
        self.service.transition_run(blocked.id, RunState.BLOCKED)
        self.service.transition_run(canceled.id, RunState.CANCELED)
        proc = self.report(job.id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = read_json(self.out / "summary.json")
        counts = summary["cohort"]["counts"]
        self.assertEqual(counts["total"], 5)
        self.assertEqual(counts["scored"], 1)
        self.assertEqual(summary["cohort"]["samples"], 0)
        for state in ("failed", "blocked", "canceled", "queued"):
            self.assertEqual(counts[state], 1)
        task_rows = (task for row in summary["candidates"] for task in row["task_results"].values())
        self.assertEqual(sum(task["runs"] for task in task_rows), 0)
        [candidate] = read_json(self.out / "tiers.json")["candidates"]
        self.assertIsNone(candidate["highest_confirmed"])
        [check] = candidate["tiers"]["T1"]["checks"]
        self.assertEqual((check["samples"], check["expected_samples"]), (0, 5))

    def test_broken_or_misidentified_scored_record_fails_report(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], seeds=[1, 2]))
        first, second = self.worker.run_drain()
        path = self.root / second.run_dir / "run-record.json"
        for problem in ("wrong record", "missing record"):
            with self.subTest(problem=problem):
                if problem == "wrong record":
                    shutil.copyfile(self.root / first.run_dir / "run-record.json", path)
                else:
                    path.unlink()
                proc = self.report(job.id)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(second.run.id, proc.stderr + proc.stdout)
                self.assertFalse(list(self.out.glob("*.json")))

    def test_report_includes_planned_runs_beyond_the_list_api_limit(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], seeds=list(range(5001))))
        proc = self.report(job.id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        counts = read_json(self.out / "summary.json")["cohort"]["counts"]
        self.assertEqual((counts["queued"], counts["total"]), (5001, 5001))
        self.assertEqual(self.service.get_job_progress(job.id).by_agent["a"]["runs"], 5001)
        [candidate] = read_json(self.out / "tiers.json")["candidates"]
        [check] = candidate["tiers"]["T1"]["checks"]
        self.assertEqual((check["samples"], check["expected_samples"]), (0, 5001))

    def test_incompatible_dataset_or_candidate_snapshot_cannot_be_pooled(self) -> None:
        base, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"]))
        hard, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"], dataset="hard"))
        write_json(self.root / "agents.json", {"agents": {"a": {"builtin": "dryrun", "model": "new"}}})
        changed, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"]))
        for other, reason in ((hard, "dataset"), (changed, "config")):
            with self.subTest(reason=reason):
                proc = self.report(base.id, other.id)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(reason, (proc.stdout + proc.stderr).lower())
                self.assertFalse((self.out / "summary.json").exists())

    def test_disjoint_candidates_can_share_report_and_failed_refresh_preserves_it(self) -> None:
        agents = self.root / "agents.json"
        write_json(agents, {"agents": {"a": {"builtin": "dryrun"}, "b": {"builtin": "manual"}}})
        a, _ = self.service.submit_job(JobCreate(suite="one", agents=["a"]))
        b, _ = self.service.submit_job(JobCreate(suite="one", agents=["b"]))
        proc = self.report(a.id, b.id)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        prior = {path: path.read_bytes() for path in self.out.iterdir()}
        write_json(agents, {"agents": {"b": {"builtin": "dryrun"}}})
        changed, _ = self.service.submit_job(JobCreate(suite="one", agents=["b"]))
        proc = self.report(a.id, b.id, changed.id)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("agent b", proc.stderr)
        self.assertEqual({path: path.read_bytes() for path in self.out.iterdir()}, prior)
