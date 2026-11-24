from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from evald.config import ServiceConfig
from evald.db import session
from evald.models import JobCreate, JobState, RunState
from evald.service import EvaldService
from evald.worker import ExecutionArtifact, Worker, WorkerConfig
from evalkit.judge import write_judge_packet
from evalkit.loader import load_task
from evalkit.runner import rescore_run, verify_run
from evalkit.util import read_json, write_json

ROOT = Path(__file__).resolve().parents[1]


class FakeWorker(Worker):
    def __init__(self, *args, outcome: str = "passed", score: float | None = 100.0, returncode: int = 0, no_record: bool = False, error_text: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self.outcome = outcome
        self.score = score
        self.returncode = returncode
        self.no_record = no_record
        self.error_text = error_text

    def _execute(self, run) -> ExecutionArtifact:
        if self.no_record:
            return ExecutionArtifact(returncode=1, error="worker_no_record", stderr="boom")
        run_dir = self.config.out_dir / run.job_id / run.id / "fake-run"
        run_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "task_score": self.score,
            "task_pass": self.outcome == "passed",
            "outcome": self.outcome,
            "seed": run.seed,
            "dataset": run.dataset,
        }
        (run_dir / "run-record.json").write_text(json.dumps(record), encoding="utf-8")
        return ExecutionArtifact(
            returncode=self.returncode,
            run_dir=run_dir,
            task_score=self.score,
            outcome=self.outcome,
            error_text=self.error_text,
        )


class EvaldWorkerTests(unittest.TestCase):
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
        self.worker_config = WorkerConfig(
            out_dir=Path(self.tmp.name) / "runs-service",
            agent_config=ROOT / "configs" / "agents.json",
            judge_config=None,
            postprocess=False,
            scorecard=False,
            timeout_seconds=60,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def submit(self, agents=None):
        job, _ = self.service.submit_job(
            JobCreate(suite="media-visual", agents=agents or ["codex"], seeds=[42])
        )
        return job

    def test_worker_scores_run(self) -> None:
        job = self.submit()
        worker = FakeWorker(self.service, self.worker_config)
        result = worker.run_once()
        self.assertIsNotNone(result)
        self.assertEqual(result.state, "scored")
        self.assertEqual(result.score, 100.0)
        run = self.service.get_run(result.run.id)
        self.assertEqual(run.state, RunState.SCORED)
        self.assertEqual(run.score, 100.0)
        self.assertIsNotNone(run.run_dir)
        refreshed = self.service.get_job(job.id)
        self.assertEqual(refreshed.state, JobState.COMPLETED)
        self.assertEqual(refreshed.counts.scored, 1)
        event_types = [event.type for event in self.service.list_events(job.id)]
        self.assertIn("run.claimed", event_types)
        self.assertEqual(self.service.get_agent_state("codex").state, "ready")

    def test_worker_blocks_service_error(self) -> None:
        job = self.submit()
        worker = FakeWorker(self.service, self.worker_config, outcome="service_error", score=0.0)
        result = worker.run_once()
        self.assertEqual(result.state, "blocked")
        refreshed = self.service.get_job(job.id)
        self.assertEqual(refreshed.state, JobState.BLOCKED)
        self.assertEqual(refreshed.counts.blocked, 1)
        self.assertEqual(self.service.get_run(result.run.id).error_class, "service_unavailable")

    def test_worker_classifies_quota_generically(self) -> None:
        job = self.submit()
        worker = FakeWorker(
            self.service,
            self.worker_config,
            outcome="service_error",
            score=0.0,
            error_text="You've reached your weekly usage limit",
        )
        result = worker.run_once()
        self.assertEqual(result.state, "blocked")
        self.assertEqual(result.error, "blocked_quota")
        run = self.service.get_run(result.run.id)
        self.assertEqual(run.error_class, "blocked_quota")
        events = [event for event in self.service.list_events(job.id) if event.type == "run.blocked"]
        self.assertTrue(events)
        self.assertEqual(events[-1].payload["cooldown_seconds"], 18000)
        self.assertEqual(self.service.get_agent_state("codex").state, "quota_blocked")
        self.service.retry_run(result.run.id)
        self.assertIsNone(self.service.claim_next_run("w"))
        self.service.clear_agent("codex")
        self.assertIsNotNone(self.service.claim_next_run("w"))

    def test_worker_classifies_auth_generically(self) -> None:
        self.submit()
        worker = FakeWorker(
            self.service,
            self.worker_config,
            outcome="service_error",
            score=0.0,
            error_text="Stored token for provider was rejected; re-login required",
        )
        result = worker.run_once()
        self.assertEqual(result.state, "blocked")
        self.assertEqual(result.error, "blocked_auth")
        run = self.service.get_run(result.run.id)
        self.assertEqual(run.error_class, "blocked_auth")

    def test_worker_fails_invalid_evaluator(self) -> None:
        job = self.submit()
        worker = FakeWorker(self.service, self.worker_config, outcome="invalid_evaluator", score=0.0)
        result = worker.run_once()
        self.assertEqual(result.state, "failed")
        refreshed = self.service.get_job(job.id)
        self.assertEqual(refreshed.state, JobState.FAILED)

    def test_worker_no_record(self) -> None:
        job = self.submit()
        worker = FakeWorker(self.service, self.worker_config, no_record=True)
        result = worker.run_once()
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.error, "worker_no_record")
        run = self.service.get_run(result.run.id)
        self.assertEqual(run.error_class, "worker_no_record")
        self.assertEqual(self.service.get_job(job.id).state, JobState.FAILED)

    def test_worker_drain(self) -> None:
        job = self.submit(agents=["codex", "kimi"])
        worker = FakeWorker(self.service, self.worker_config)
        results = worker.run_drain()
        self.assertEqual(len(results), 2)
        self.assertTrue(all(result.state == "scored" for result in results))
        self.assertEqual(self.service.get_job(job.id).state, JobState.COMPLETED)
        self.assertEqual(self.service.get_job(job.id).counts.scored, 2)

    def test_worker_empty_queue(self) -> None:
        worker = FakeWorker(self.service, self.worker_config)
        self.assertIsNone(worker.run_once())
        self.assertEqual(worker.run_drain(), [])

    def test_worker_reraises_run_failed(self) -> None:
        job = self.submit()
        run = self.service.claim_next_run("first")
        self.assertEqual(run.job_id, job.id)
        self.service.transition_run(run.id, RunState.FAILED, error_class="timeout")
        retried = self.service.retry_run(run.id)
        self.assertEqual(retried.state, RunState.QUEUED)
        worker = FakeWorker(self.service, self.worker_config)
        result = worker.run_once()
        self.assertEqual(result.run.id, run.id)
        self.assertEqual(result.state, "scored")
        self.assertEqual(result.run.attempts, 2)

    def test_reclaimed_run_ignores_old_workers_result(self) -> None:
        for outcome in ("passed", "service_error", "exception"):
            with self.subTest(outcome=outcome):
                job = self.submit()
                old = FakeWorker(self.service, self.worker_config, worker_id="old")
                replacement = None
                events_at_claim = None

                def finish_after_recovery(run):
                    nonlocal replacement, events_at_claim
                    with session(self.config.db_path) as conn:
                        conn.execute("UPDATE runs SET heartbeat_at = '2000-01-01' WHERE id = ?", (run.id,))
                    self.assertEqual(self.service.recover_stale_runs(), [run.id])
                    replacement = self.service.claim_next_run("replacement")
                    events_at_claim = self.service.list_events()
                    if outcome == "exception":
                        raise RuntimeError("old candidate process failed")
                    return ExecutionArtifact(
                        returncode=0, run_dir=old.config.out_dir / "old-result", task_score=10,
                        outcome=outcome, error_text="You've reached your weekly usage limit",
                    )

                with patch.object(old, "_execute", side_effect=finish_after_recovery):
                    result = old.run_once()

                self.assertEqual(result.error, "attempt_lost")
                self.assertEqual(replacement.attempts, 2)
                self.assertEqual(result.run, replacement)
                self.assertEqual(self.service.get_run(replacement.id), replacement)
                self.assertEqual(self.service.get_job(job.id).counts.running, 1)
                self.assertEqual(self.service.list_events(), events_at_claim)
                self.assertEqual(self.service.get_agent_state("codex").state, "ready")
                self.service.transition_run(replacement.id, RunState.SCORED, attempt=replacement.attempts)

    def test_cancel_during_judge_discards_late_result(self) -> None:
        config = replace(
            self.worker_config, judge_config=ROOT / "configs/judge.example.json", postprocess=True, scorecard=True,
        )
        for exit_code in (0, 1):
            with self.subTest(exit_code=exit_code):
                job = self.submit()
                events_at_cancel = None
                commands = []

                def cancel_while_judging(command, cwd, timeout):
                    nonlocal events_at_cancel
                    commands.append(command[3])
                    self.assertEqual(self.service.list_runs(job_id=job.id)[0].state, RunState.JUDGING)
                    self.service.cancel_job(job.id)
                    events_at_cancel = self.service.list_events()
                    return subprocess.CompletedProcess(command, exit_code, "", "judge returned after cancellation")

                result = FakeWorker(self.service, config, runner=cancel_while_judging).run_once()
                self.assertEqual(result.error, "attempt_lost")
                self.assertEqual(result.run.state, RunState.CANCELED)
                self.assertEqual(self.service.get_job(job.id).state, JobState.CANCELED)
                self.assertEqual(self.service.list_events(), events_at_cancel)
                self.assertEqual(commands, ["judge"])

    def test_worker_heartbeats_through_judge_and_scorecard(self) -> None:
        self.submit()
        config = replace(
            self.worker_config, judge_config=ROOT / "configs/judge.example.json",
            postprocess=True, scorecard=True, heartbeat_interval=1,
        )
        pulse = threading.Event()
        heartbeat = self.service.heartbeat_run
        commands = []

        def observe_heartbeat(run_id, attempt):
            renewed = heartbeat(run_id, attempt)
            if renewed:
                pulse.set()
            return renewed

        def wait_for_heartbeat(command, cwd, timeout):
            commands.append(command[3])
            pulse.clear()
            self.assertTrue(pulse.wait(timeout=5), f"missing heartbeat during {command[3]}")
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch.object(self.service, "heartbeat_run", side_effect=observe_heartbeat):
            result = FakeWorker(self.service, config, runner=wait_for_heartbeat).run_once()
        self.assertIsNone(result.error, result.error)
        self.assertEqual(result.run.state, RunState.SCORED)
        self.assertEqual(commands, ["judge", "scorecard"])


class WorkerExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # The worker launches Python from the temporary service root.
        python_path = os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH"))))
        self.enterContext(patch.dict(os.environ, PYTHONPATH=python_path))

    def make_worker(self, tasks_dir: str = "tasks", task_repeats: int = 1) -> Worker:
        task_dir = self.root / tasks_dir / "delivery" / "text-fixture"
        shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", task_dir)
        task_file = task_dir / "task.json"
        task = json.loads(task_file.read_text(encoding="utf-8"))
        task.update(repeats=task_repeats, datasets={"hard": {}})
        task_file.write_text(json.dumps(task), encoding="utf-8")

        suites = self.root / "suites"
        suites.mkdir()
        suite = {"id": "one", "tasks": [task["id"]]}
        (suites / "one.json").write_text(json.dumps(suite), encoding="utf-8")
        agents = self.root / "agents.json"
        write_json(agents, {"agents": {"dryrun": {"builtin": "dryrun", "model": "submitted-model"}}})
        config = ServiceConfig(
            root=self.root,
            db_path=Path("var/evald.db"),
            tasks_dir=Path(tasks_dir),
            agents_config=agents,
            worker={"postprocess": False, "scorecard": False, "timeout_seconds": 30},
        )
        service = EvaldService(config)
        service.init()
        return Worker(service, WorkerConfig.from_service(config))

    def test_worker_cli_returns_completed_attempts(self) -> None:
        worker = self.make_worker()
        config_path = self.root / "service.json"
        write_json(config_path, {
            "db_path": "var/evald.db", "agents_config": "agents.json", "worker": worker.service.config.worker,
        })
        for mode in ("--once", "--drain"):
            with self.subTest(mode=mode):
                job, _ = worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"]))
                proc = subprocess.run(
                    [sys.executable, "-m", "evald", "worker", mode, "--config", str(config_path)],
                    cwd=self.root, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                data = json.loads(proc.stdout)
                result = data if mode == "--once" else data[0]
                self.assertEqual(result["state"], "scored")
                self.assertEqual(result["run"]["job_id"], job.id)
                self.assertEqual(result["run"]["attempts"], 1)

    def test_each_queue_entry_executes_one_repeat_from_the_configured_task_bank(self) -> None:
        worker = self.make_worker(tasks_dir="custom-bank", task_repeats=2)
        job, _ = worker.service.submit_job(
            JobCreate(suite="one", agents=["dryrun"], seeds=[42, 43], repeats=2, dataset="hard")
        )
        results = worker.run_drain()
        self.assertEqual(len(results), 4)
        self.assertEqual(worker.service.get_job(job.id).counts.scored, 4)
        records = []
        pairs = []
        for run in worker.service.list_runs(job_id=job.id):
            self.assertIsNotNone(run.run_dir)
            path = self.root / run.run_dir / "run-record.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(record["task_id"], run.task_id)
            self.assertEqual(record["config_id"], run.agent)
            self.assertEqual(record["dataset"], "hard")
            self.assertEqual(record["task_score"], 100)
            self.assertEqual(record["seed"], run.seed)
            self.assertEqual(record["repeat_index"], run.repeat_index + 1)
            pairs.append((record["seed"], record["repeat_index"]))
            records.append(path)
        self.assertCountEqual(pairs, [(42, 1), (42, 2), (43, 1), (43, 2)])
        self.assertCountEqual(worker.config.out_dir.rglob("run-record.json"), records)

    def test_submitted_inputs_survive_live_edits_removal_and_worker_restart(self) -> None:
        worker = self.make_worker()
        config = worker.service.config
        task_dir = config.tasks_dir / "delivery" / "text-fixture"
        spec_path = task_dir / "task.json"
        spec = read_json(spec_path)
        spec["datasets"]["hard"] = {"prompt_file": "hard.md", "fixtures_dir": "fixtures-hard"}
        write_json(spec_path, spec)
        prompt = task_dir / "hard.md"
        prompt.write_text("Submitted hard prompt", encoding="utf-8")
        fixtures = task_dir / "fixtures-hard"
        fixtures.mkdir()
        (fixtures / "input.txt").write_text("Submitted fixture", encoding="utf-8")
        solution = task_dir / "solution-hard"
        shutil.copytree(task_dir / "solution", solution)
        (solution / "output.txt").write_text("Submitted solution", encoding="utf-8")
        task_hash = load_task(task_dir).task_hash

        job, _ = worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"], dataset="hard"))
        prompt.write_text("Updated hard prompt", encoding="utf-8")
        (solution / "hello.txt").write_text("Updated solution", encoding="utf-8")
        write_json(config.agents_config, {"agents": {"dryrun": {"builtin": "manual", "model": "updated-model"}}})
        shutil.rmtree(task_dir)
        config.agents_config.unlink()

        service = EvaldService(config)
        service.init()
        judge_config = self.root / "judge.json"
        scores = {
            "dimensions": [{"id": "correctness", "score": 5}],
            "overall": {"score": 95, "confidence": 1, "recommendation": "accept"},
        }
        judge_command = [
            sys.executable, "-c",
            "import sys\nassert 'Submitted hard prompt' in sys.stdin.read()\nprint(sys.argv[1])",
            json.dumps(scores),
        ]
        write_json(judge_config, {"judge": {"command": judge_command, "cwd": str(self.root)}})
        worker_config = replace(WorkerConfig.from_service(config), postprocess=True, judge_config=judge_config)
        result = Worker(service, worker_config).run_once()
        self.assertIsNotNone(result)
        self.assertEqual(result.state, "scored", result.error)
        self.assertIsNone(result.error)
        run_dir = self.root / result.run.run_dir
        record = read_json(run_dir / "run-record.json")
        manifest = service.get_job(job.id).manifest
        self.assertEqual(manifest.tasks["dev-smoke"], task_hash)
        self.assertEqual(record["input_manifest_sha256"], task_hash)
        self.assertEqual(record["frozen_inputs"]["agent_config_sha256"], manifest.agents["dryrun"].config_hash)
        self.assertEqual(manifest.agents["dryrun"].model, "submitted-model")
        self.assertEqual(record["model_observed"], "submitted-model")
        self.assertEqual(record["dataset"], "hard")
        self.assertEqual(record["task_score"], 100)
        workspace = Path(record["artifacts"]["workspace"])
        self.assertEqual(Path(record["artifacts"]["prompt_path"]).read_text(encoding="utf-8"), "Submitted hard prompt")
        self.assertEqual((workspace / "input.txt").read_text(encoding="utf-8"), "Submitted fixture")
        self.assertEqual((workspace / "output.txt").read_text(encoding="utf-8"), "Submitted solution")

        self.assertEqual(record["judge"]["overall"]["score"], 95)
        packet = read_json(run_dir / "judge-packet.json")
        self.assertEqual(packet["task"]["prompt"], "Submitted hard prompt")
        self.assertCountEqual(packet["changes"]["added"], ["hello.txt", "output.txt"])
        self.assertTrue(packet["verification"]["task_pass"])
        original_verification = read_json(run_dir / "verification.json")
        (workspace / "hello.txt").unlink()
        self.assertEqual(verify_run(run_dir)["task_score"], 0)
        write_json(run_dir / "verification.json", original_verification)
        self.assertEqual(rescore_run(run_dir)["task_score"], 100)

    def test_changed_snapshot_rejects_later_verification_rescoring_and_judging(self) -> None:
        worker = self.make_worker()
        worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"]))
        result = worker.run_once()
        self.assertEqual(result.state, "scored", result.error)
        run_dir = self.root / result.run.run_dir
        record = read_json(run_dir / "run-record.json")
        snapshot = Path(record["artifacts"]["task_pack"])
        (snapshot / "prompt.md").write_text("Edited after execution", encoding="utf-8")
        for operation in (verify_run, rescore_run, write_judge_packet):
            with self.subTest(operation=operation.__name__), self.assertRaisesRegex(ValueError, "snapshot changed"):
                operation(run_dir)

    def test_legacy_job_without_snapshots_completes_with_live_inputs(self) -> None:
        worker = self.make_worker()
        config = worker.service.config
        job, _ = worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"]))
        old_manifest = job.manifest.model_dump(exclude={"inputs_version", "task_resources"})
        with session(config.db_path) as conn:
            conn.execute("UPDATE jobs SET manifest_json = ? WHERE id = ?", (json.dumps(old_manifest), job.id))
        shutil.rmtree(config.inputs_dir / job.id)
        write_json(config.agents_config, {"agents": {"dryrun": {"builtin": "dryrun", "model": "live-model"}}})

        result = worker.run_once()
        self.assertEqual(result.state, "scored", result.error)
        record = read_json(self.root / result.run.run_dir / "run-record.json")
        self.assertEqual(record["task_score"], 100)
        self.assertEqual(record["model_observed"], "live-model")
        self.assertNotIn("frozen_inputs", record)

    def test_worker_and_reverification_keep_submitted_dataset_when_environment_changes(self) -> None:
        worker = self.make_worker()
        spec_path = self.root / "tasks/delivery/text-fixture/task.json"
        spec = read_json(spec_path)
        spec["verification"]["commands"] = [{
            "command": [
                sys.executable, "-c",
                "import json, os; print(json.dumps({'checks': [{'id': 'content', 'passed': "
                "'EVALKIT_DATASET' not in os.environ}]}))",
            ],
        }]
        write_json(spec_path, spec)
        worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"]))
        with patch.dict(os.environ, EVALKIT_DATASET="hard"):
            result = worker.run_once()
            self.assertEqual(result.state, "scored", result.error)
            run_dir = self.root / result.run.run_dir
            self.assertIsNone(read_json(run_dir / "run-record.json")["dataset"])
            verification = run_dir / "verification.json"
            self.assertTrue(read_json(verification)["checks"][0]["passed"])
            verify_run(run_dir)
            self.assertTrue(read_json(verification)["checks"][0]["passed"])

    def test_changed_candidate_snapshot_fails_before_starting_candidate(self) -> None:
        worker = self.make_worker()
        job, _ = worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"]))
        snapshot = worker.service.config.inputs_dir / job.id / "agents.json"
        agents = read_json(snapshot)
        agents["agents"]["dryrun"]["model"] = "changed-model"
        write_json(snapshot, agents)

        runner = Mock()
        result = Worker(worker.service, worker.config, runner=runner).run_once()
        self.assertEqual(result.state, "failed")
        self.assertIn("snapshot changed for agent dryrun", result.error)
        self.assertIsNone(result.run.score)
        runner.assert_not_called()

    def test_retry_without_new_record_does_not_score_previous_attempt(self) -> None:
        worker = self.make_worker()
        job, _ = worker.service.submit_job(JobCreate(suite="one", agents=["dryrun"]))

        def interrupt_after_execution(command, cwd, timeout):
            worker.runner(command, cwd, timeout).check_returncode()
            raise RuntimeError("simulated interruption after evalkit wrote its record")

        interrupted = Worker(worker.service, worker.config, runner=interrupt_after_execution).run_once()
        self.assertEqual(interrupted.state, "failed")
        [previous] = worker.config.out_dir.rglob("run-record.json")
        self.assertEqual(json.loads(previous.read_text(encoding="utf-8"))["task_score"], 100)

        worker.service.retry_run(interrupted.run.id)
        failed_process = Mock(return_value=subprocess.CompletedProcess([], 2, "", "simulated failure"))
        retried = Worker(worker.service, worker.config, runner=failed_process).run_once()
        self.assertEqual(retried.run.id, interrupted.run.id)
        self.assertEqual(retried.state, "failed")
        self.assertEqual(retried.error, "worker_no_record")
        self.assertIsNone(retried.run.score)
        self.assertIsNone(retried.run.run_dir)
        self.assertEqual(worker.service.get_job(job.id).counts.scored, 0)
        self.assertTrue(previous.is_file())


if __name__ == "__main__":
    unittest.main()
