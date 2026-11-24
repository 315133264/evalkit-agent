from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from evald.config import ServiceConfig
from evald.db import session
from evald.errors import ErrorPolicy
from evald.models import JobCreate, JobState, RunState
from evald.service import (
    ConflictError,
    EvaldService,
    EvaldValidationError,
    NotFoundError,
)

ROOT = Path(__file__).resolve().parents[1]


class EvaldServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ServiceConfig(
            root=ROOT,
            db_path=Path(self.tmp.name) / "evald.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
        )
        self.service = EvaldService(self.config)
        self.service.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_submit_creates_runs(self) -> None:
        job, created = self.service.submit_job(JobCreate(suite="core", agents=["codex"], seeds=[42]))
        self.assertTrue(created)
        self.assertEqual(job.total_runs, 9)
        self.assertEqual(job.counts.queued, 9)
        self.assertEqual(job.state, JobState.QUEUED)
        runs = self.service.list_runs(job_id=job.id)
        self.assertEqual(len(runs), 9)
        core = next(item for item in self.service.catalog().suites if item.id == "core")
        self.assertEqual({run.task_id for run in runs}, set(core.tasks))
        self.assertTrue(all(run.state == RunState.QUEUED for run in runs))

    def test_idempotent_submit(self) -> None:
        payload = JobCreate(
            suite="media-visual",
            agents=["codex"],
            seeds=[42],
            idempotency_key="same-key",
        )
        first, created_first = self.service.submit_job(payload)
        second, created_second = self.service.submit_job(payload)
        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.service.list_runs(job_id=first.id)), 1)

    def test_invalid_suite_and_agent(self) -> None:
        with self.assertRaises(EvaldValidationError):
            self.service.submit_job(JobCreate(suite="no-such-suite", agents=["codex"]))
        with self.assertRaises(EvaldValidationError):
            self.service.submit_job(JobCreate(suite="core", agents=["no-such-agent"]))
        with self.assertRaises(EvaldValidationError):
            self.service.submit_job(JobCreate(suite="core", agents=["codex", "codex"]))
        with self.assertRaises(EvaldValidationError):
            self.service.submit_job(JobCreate(suite="core", agents=["codex"], seeds=[42, 42]))

    def test_idempotent_submission_freezes_selected_execution_configs_once(self) -> None:
        override = Path(self.tmp.name) / "worker-agents.json"
        candidate = {"builtin": "dryrun", "model": "submission-model", "env": {"TEST_SETTING": "private-value"}}
        override.write_text(json.dumps({"agents": {"codex": candidate, "other": {"builtin": "manual"}}}))
        config = replace(self.config, worker={"agent_config": str(override)})
        request = JobCreate(suite="media-visual", agents=["codex"], idempotency_key="once")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: EvaldService(config).submit_job(request), range(2)))
        (job, _), (other, _) = results
        self.assertCountEqual([created for _, created in results], [True, False])
        self.assertEqual(job.id, other.id)
        self.assertEqual(list(config.inputs_dir.iterdir()), [config.inputs_dir / job.id])
        self.assertEqual(job.manifest.agents["codex"].model, "submission-model")
        self.assertNotIn("private-value", job.manifest.model_dump_json())
        snapshot = config.inputs_dir / job.id / "agents.json"
        self.assertEqual(json.loads(snapshot.read_text()), {"agents": {"codex": candidate}})
        override.unlink()
        replay, created = EvaldService(config).submit_job(request)
        self.assertFalse(created)
        self.assertEqual(replay.manifest, job.manifest)

    def test_incomplete_task_snapshot_rolls_back_job_and_can_be_resubmitted(self) -> None:
        root = Path(self.tmp.name)
        source = ROOT / "tasks" / "examples" / "dev-smoke"
        for name in ("first", "second"):
            pack = root / "tasks" / name
            shutil.copytree(source, pack)
            spec = json.loads((pack / "task.json").read_text())
            (pack / "task.json").write_text(json.dumps({**spec, "id": name}))
        (root / "suites").mkdir()
        (root / "suites" / "two.json").write_text(json.dumps({"id": "two", "tasks": ["first", "second"]}))
        rubric = root / "tasks" / "second" / "rubric.json"
        rubric.unlink()
        service = EvaldService(ServiceConfig(root=root, db_path=self.config.db_path, agents_config=self.config.agents_config))
        request = JobCreate(suite="two", agents=["codex"], idempotency_key="retry")
        with self.assertRaisesRegex(EvaldValidationError, "cannot snapshot task second"):
            service.submit_job(request)
        self.assertEqual(service.list_jobs(), [])
        self.assertEqual(list(service.config.inputs_dir.iterdir()), [])
        shutil.copy2(source / "rubric.json", rubric)
        job, created = service.submit_job(request)
        self.assertTrue(created)
        self.assertEqual(job.counts.queued, 2)

    def test_cancel_job(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="core", agents=["codex"]))
        canceled = self.service.cancel_job(job.id)
        self.assertEqual(canceled.state, JobState.CANCELED)
        self.assertEqual(canceled.counts.canceled, 9)
        self.assertEqual(canceled.counts.queued, 0)
        runs = self.service.list_runs(job_id=job.id)
        self.assertTrue(all(run.state == RunState.CANCELED for run in runs))

    def test_transition_to_completed(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.list_runs(job_id=job.id)[0]
        run = self.service.transition_run(run.id, RunState.RUNNING)
        self.assertIsNotNone(run.started_at)
        run = self.service.transition_run(run.id, RunState.VERIFYING)
        run = self.service.transition_run(run.id, RunState.JUDGING)
        run = self.service.transition_run(run.id, RunState.SCORED, score=100.0, outcome="passed")
        self.assertEqual(run.state, RunState.SCORED)
        self.assertEqual(run.score, 100.0)
        refreshed = self.service.get_job(job.id)
        self.assertEqual(refreshed.state, JobState.COMPLETED)
        self.assertEqual(refreshed.counts.scored, 1)

    def test_invalid_transition(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.list_runs(job_id=job.id)[0]
        with self.assertRaises(ConflictError):
            self.service.transition_run(run.id, RunState.SCORED, score=100.0)

    def test_retry_failed_run(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.claim_next_run("w1")
        self.service.transition_run(run.id, RunState.FAILED, error_class="timeout")
        failed_job = self.service.get_job(job.id)
        self.assertEqual(failed_job.state, JobState.FAILED)
        retried = self.service.retry_run(run.id)
        self.assertEqual(retried.state, RunState.QUEUED)
        self.assertEqual(retried.attempts, 1)
        queued_job = self.service.get_job(job.id)
        self.assertEqual(queued_job.state, JobState.QUEUED)
        self.assertEqual(self.service.claim_next_run("w2").attempts, 2)

    def test_retry_preserves_running_sibling_job_state(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"], seeds=[1, 2]))
        failed = self.service.claim_next_run("w1")
        self.service.transition_run(failed.id, RunState.FAILED)
        sibling = self.service.claim_next_run("w2")
        self.assertNotEqual(sibling.id, failed.id)
        self.service.retry_run(failed.id)
        refreshed = self.service.get_job(job.id)
        self.assertEqual(refreshed.state, JobState.RUNNING)
        self.assertEqual((refreshed.counts.running, refreshed.counts.queued), (1, 1))

    def test_cancel_completed_conflict(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.list_runs(job_id=job.id)[0]
        self.service.transition_run(run.id, RunState.RUNNING)
        self.service.transition_run(run.id, RunState.SCORED, score=100.0, outcome="passed")
        with self.assertRaises(ConflictError):
            self.service.cancel_job(job.id)

    def test_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.service.get_job("job_missing")
        with self.assertRaises(NotFoundError):
            self.service.get_run("run_missing")

    def test_claim_next_run_respects_agent_concurrency(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="core", agents=["codex"]))
        first = self.service.claim_next_run("w1")
        self.assertIsNotNone(first)
        self.assertEqual(first.state, RunState.RUNNING)
        self.assertEqual(first.attempts, 1)
        self.assertIsNone(self.service.claim_next_run("w2"))
        self.service.transition_run(first.id, RunState.SCORED, score=100.0, outcome="passed")
        second = self.service.claim_next_run("w2")
        self.assertIsNotNone(second)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(self.service.get_job(job.id).state, JobState.RUNNING)

    def test_claim_priority(self) -> None:
        low, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"], priority=0))
        high, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"], priority=10))
        claimed = self.service.claim_next_run("w")
        self.assertEqual(claimed.job_id, high.id)
        self.assertNotEqual(claimed.job_id, low.id)

    def test_manifest_snapshot(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="core", agents=["codex"], seeds=[42]))
        manifest = job.manifest
        self.assertIsNotNone(manifest)
        assert manifest is not None
        self.assertEqual(manifest.framework_version, "0.2.0")
        self.assertEqual(manifest.service_version, "0.1.0")
        self.assertEqual(manifest.suite_id, "core")
        self.assertEqual(len(manifest.tasks), 9)
        self.assertTrue(all(len(value) == 64 for value in manifest.tasks.values()))
        self.assertIn("codex", manifest.agents)
        self.assertEqual(len(manifest.agents["codex"].config_hash), 64)
        self.assertTrue(manifest.config_hash)
        snapshot = self.config.db_path.parent / "manifests" / f"{job.id}.json"
        self.assertTrue(snapshot.is_file())

    def test_compatibility(self) -> None:
        first, _ = self.service.submit_job(JobCreate(suite="core", agents=["codex"]))
        second, _ = self.service.submit_job(JobCreate(suite="core", agents=["kimi"]))
        result = self.service.check_compatibility([first.id, second.id])
        self.assertTrue(result.comparable)
        self.assertEqual(result.reasons, [])
        strict = self.service.check_compatibility([first.id, second.id], require_same_agent_configs=True)
        self.assertFalse(strict.comparable)
        self.assertIn("agent config hash differs", strict.reasons)
        other, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        mixed = self.service.check_compatibility([first.id, other.id])
        self.assertFalse(mixed.comparable)
        self.assertIn("suite differs", mixed.reasons)
        dataset, _ = self.service.submit_job(JobCreate(suite="core", agents=["codex"], dataset="generation"))
        dataset_result = self.service.check_compatibility([first.id, dataset.id])
        self.assertFalse(dataset_result.comparable)
        self.assertIn("dataset differs", dataset_result.reasons)

    def test_task_hash_change_breaks_compatibility(self) -> None:
        root = Path(self.tmp.name) / "versioned"
        tasks = root / "tasks"
        suites = root / "suites"
        tasks.mkdir(parents=True)
        suites.mkdir(parents=True)
        shutil.copytree(ROOT / "tasks" / "core" / "d3-visual", tasks / "d3-visual")
        (suites / "one.json").write_text(
            json.dumps({"schema_version": "0.1", "id": "one", "tasks": ["d3-visual"], "repeats": 1}),
            encoding="utf-8",
        )
        config = ServiceConfig(
            root=root,
            db_path=root / "evald.db",
            suites_dir=suites,
            tasks_dir=tasks,
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
        )
        service = EvaldService(config)
        service.init()
        first, _ = service.submit_job(JobCreate(suite="one", agents=["codex"]))
        prompt = tasks / "d3-visual" / "prompt.md"
        prompt.write_text(prompt.read_text(encoding="utf-8") + "\nversioned change\n", encoding="utf-8")
        (tasks / "d3-visual").rename(tasks / "relocated-pack")
        second, _ = service.submit_job(JobCreate(suite="one", agents=["codex"]))
        result = service.check_compatibility([first.id, second.id])
        self.assertFalse(result.comparable)
        self.assertIn("task hashes differ", result.reasons)

    def test_calibration_summary(self) -> None:
        calib = Path(self.tmp.name) / "calib"
        (calib / "labels").mkdir(parents=True)
        (calib / "manifest.json").write_text(
            json.dumps(
                {
                    "packets": [
                        {"calibration_id": "cal-a", "track": "code"},
                        {"calibration_id": "cal-b", "track": "media"},
                        {"calibration_id": "cal-c", "track": "media"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (calib / "labels" / "cal-a.json").write_text(
            json.dumps({"overall": 90, "recommendation": "accept", "dimensions": {}}),
            encoding="utf-8",
        )
        (calib / "labels" / "cal-b.json").write_text(
            json.dumps({"overall": None, "recommendation": "", "dimensions": {}}),
            encoding="utf-8",
        )
        config = ServiceConfig(
            root=ROOT,
            db_path=Path(self.tmp.name) / "calib.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
            calibration_dir=calib,
            calibration_url="http://example.test/calibration",
        )
        service = EvaldService(config)
        service.init()
        summary = service.calibration_summary()
        self.assertEqual(summary.total, 3)
        self.assertEqual(summary.labeled, 1)
        self.assertEqual(summary.in_progress, 1)
        self.assertEqual(summary.by_track["code"].labeled, 1)
        self.assertEqual(summary.by_track["media"].total, 2)
        self.assertEqual(summary.url, "http://example.test/calibration")

    def test_job_progress(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        progress = self.service.get_job_progress(job.id)
        self.assertEqual(progress.total, 1)
        self.assertEqual(progress.queued, 1)
        self.assertEqual(progress.percent, 0.0)
        self.assertFalse(progress.terminal)
        self.assertEqual(progress.by_agent["codex"]["runs"], 1)
        run = self.service.claim_next_run("w")
        progress = self.service.get_job_progress(job.id)
        self.assertEqual(progress.running, 1)
        self.service.transition_run(run.id, RunState.SCORED, score=100.0, outcome="passed")
        progress = self.service.get_job_progress(job.id)
        self.assertEqual(progress.scored, 1)
        self.assertEqual(progress.percent, 100.0)
        self.assertTrue(progress.terminal)
        self.assertEqual(len(progress.recent), 1)
        self.assertEqual(progress.recent[0]["score"], 100.0)

    def test_recover_stale_run(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.claim_next_run("w")
        self.assertEqual(run.state, RunState.RUNNING)
        self.service.transition_run(run.id, RunState.VERIFYING, run_dir="attempt-1/result", score=75, outcome="passed")
        self.service.transition_run(run.id, RunState.JUDGING)
        with session(self.config.db_path) as conn:
            conn.execute("UPDATE runs SET heartbeat_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (run.id,))
        with ThreadPoolExecutor(max_workers=2) as pool:
            recoveries = list(pool.map(self.service.recover_stale_runs, [60, 60]))
        self.assertCountEqual(recoveries, [[run.id], []])
        refreshed = self.service.get_run(run.id)
        self.assertEqual(refreshed.state, RunState.QUEUED)
        self.assertEqual(refreshed.error_class, "worker_lost")
        self.assertEqual(refreshed.attempts, run.attempts)
        self.assertIsNone(refreshed.run_dir)
        self.assertIsNone(refreshed.outcome)
        self.assertIsNone(refreshed.score)
        self.assertFalse(self.service.heartbeat_run(run.id, run.attempts))
        self.assertEqual(self.service.get_job(job.id).state, JobState.QUEUED)
        claimed = self.service.claim_next_run("w2")
        self.assertEqual(claimed.id, run.id)
        self.assertEqual(claimed.attempts, run.attempts + 1)
        self.assertIsNone(claimed.error_class)
        events = self.service.list_events(job.id)
        self.assertCountEqual([e.payload["attempt"] for e in events if e.type == "run.claimed"], [1, 2])
        self.assertEqual([e.payload["attempt"] for e in events if e.type == "run.recovered"], [1])

    def test_old_heartbeat_cannot_extend_reclaimed_legacy_attempt(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.list_runs(job_id=job.id)[0]
        # Prior service versions could leave gaps in the attempt sequence.
        with session(self.config.db_path) as conn:
            conn.execute("UPDATE runs SET attempts = 7 WHERE id = ?", (run.id,))
        claimed = self.service.claim_next_run("w")
        self.assertEqual(claimed.attempts, 8)
        stale_time = "2000-01-01T00:00:00+00:00"
        with session(self.config.db_path) as conn:
            conn.execute("UPDATE runs SET heartbeat_at = ? WHERE id = ?", (stale_time, run.id))
        self.assertFalse(self.service.heartbeat_run(run.id, 7))
        self.assertEqual(self.service.get_run(run.id).heartbeat_at, stale_time)
        self.assertTrue(self.service.heartbeat_run(run.id, 8))
        self.assertEqual(self.service.recover_stale_runs(60), [])
        self.service.cancel_job(job.id)
        self.assertFalse(self.service.heartbeat_run(run.id, 8))

    def test_worker_result_rolls_back_if_agent_update_fails(self) -> None:
        job, _ = self.service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        run = self.service.claim_next_run()
        events = self.service.list_events()
        with session(self.config.db_path) as conn:
            conn.execute(
                "CREATE TRIGGER refuse_agent_update BEFORE INSERT ON agent_state "
                "BEGIN SELECT RAISE(ABORT, 'agent write failed'); END"
            )
        quota = ErrorPolicy().classify("service_error", "quota exceeded")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "agent write failed"):
            self.service.transition_run(
                run.id, RunState.BLOCKED, attempt=run.attempts, error_class=quota.error_class,
                event_type="run.blocked", agent_block=quota,
            )
        self.assertEqual(self.service.get_run(run.id), run)
        self.assertEqual(self.service.get_job(job.id).state, JobState.RUNNING)
        self.assertEqual(self.service.list_events(), events)
        self.assertEqual(self.service.get_agent_state("codex").state, "ready")

    def test_catalog(self) -> None:
        catalog = self.service.catalog()
        self.assertGreaterEqual(len(catalog.suites), 25)
        self.assertGreaterEqual(len(catalog.agents), 4)
        self.assertGreaterEqual(len(catalog.tasks), 38)
        self.assertTrue(any(item.id == "core" for item in catalog.suites))
        agents = {item.id: item for item in catalog.agents}
        self.assertEqual(agents["codex"].capabilities.kind, "cli")
        self.assertIn("desktop", agents["zcode"].capabilities.resources)
        self.assertEqual(agents["kimi"].capabilities.quota.get("mode"), "window")

    def test_dataset_repeat_and_seed_expansion(self) -> None:
        job, _ = self.service.submit_job(
            JobCreate(
                suite="media-generation-strict",
                agents=["codex", "kimi"],
                seeds=[42, 43],
                dataset="generation",
                repeats=2,
            )
        )
        self.assertEqual(job.total_runs, 4 * 2 * 2 * 2)
        runs = self.service.list_runs(job_id=job.id)
        self.assertEqual(len(runs), 32)
        self.assertTrue(all(run.dataset == "generation" for run in runs))
        self.assertEqual({run.repeat_index for run in runs}, {0, 1})


if __name__ == "__main__":
    unittest.main()
