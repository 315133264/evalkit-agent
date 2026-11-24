"""Worker execution loop for evald."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Callable

from evalkit.loader import find_task
from evalkit.util import PRIVATE_INPUTS_ENV, write_json

from .config import ServiceConfig
from .errors import ErrorPolicy
from .inputs import resolve_run_inputs
from .models import Run, RunState
from .service import AttemptLostError, EvaldService

logger = logging.getLogger("evald.worker")


@dataclass(frozen=True)
class WorkerConfig:
    out_dir: Path
    agent_config: Path
    judge_config: Path | None
    postprocess: bool = True
    scorecard: bool = True
    timeout_seconds: float = 7200.0
    poll_interval: float = 5.0
    python: str = sys.executable
    max_runs: int | None = None
    error_policy: Path | None = None
    heartbeat_interval: float = 30.0

    @classmethod
    def from_service(cls, config: ServiceConfig) -> "WorkerConfig":
        raw = dict(config.worker or {})

        def resolve(value: str | Path | None, default: Path) -> Path:
            path = Path(value) if value not in (None, "") else default
            return path.resolve() if path.is_absolute() else (config.root / path).resolve()

        judge_raw = raw.get("judge_config", "configs/judge.json")
        judge = resolve(judge_raw, config.root / "configs/judge.example.json") if judge_raw else None
        return cls(
            out_dir=resolve(raw.get("out_dir"), config.root / "runs-service"),
            agent_config=config.execution_agents_config,
            judge_config=judge,
            postprocess=bool(raw.get("postprocess", True)),
            scorecard=bool(raw.get("scorecard", True)),
            timeout_seconds=float(raw.get("timeout_seconds", 7200)),
            poll_interval=float(raw.get("poll_interval_seconds", 5)),
            python=str(raw.get("python") or sys.executable),
            max_runs=int(raw["max_runs"]) if raw.get("max_runs") is not None else None,
            error_policy=resolve(raw.get("error_policy"), config.root / "configs/error_policy.json"),
            heartbeat_interval=float(raw.get("heartbeat_interval_seconds", 30)),
        )


@dataclass
class ExecutionArtifact:
    returncode: int
    run_dir: Path | None = None
    task_score: float | None = None
    outcome: str | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None
    error_text: str = ""


@dataclass
class WorkerResult:
    run: Run
    state: str
    score: float | None = None
    outcome: str | None = None
    run_dir: str | None = None
    returncode: int | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return {**vars(self), "run": self.run.model_dump(mode="json")}


def default_runner(
    command: list[str], cwd: Path, timeout: float, *, private_inputs: Path | None = None,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if private_inputs is not None:
        env[PRIVATE_INPUTS_ENV] = str(private_inputs)
    if "--dataset" in command:
        env.pop("EVALKIT_DATASET", None)
    return subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env)


class Worker:
    def __init__(
        self,
        service: EvaldService,
        config: WorkerConfig,
        *,
        worker_id: str = "worker",
        runner: Callable[[list[str], Path, float], subprocess.CompletedProcess] | None = None,
    ):
        self.service = service
        self.config = config
        self.worker_id = worker_id
        self.runner = runner or partial(default_runner, private_inputs=service.config.inputs_dir)
        self.error_policy = ErrorPolicy.from_file(config.error_policy)

    @contextmanager
    def _heartbeat(self, run: Run):
        interval = max(1.0, float(self.config.heartbeat_interval))
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(interval):
                try:
                    if not self.service.heartbeat_run(run.id, run.attempts):
                        return
                except Exception:  # noqa: BLE001
                    logger.warning("heartbeat failed for %s attempt %s", run.id, run.attempts, exc_info=True)

        thread = threading.Thread(target=loop, daemon=True, name=f"heartbeat-{run.id}")
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=2)

    def _check_attempt(self, run: Run) -> None:
        if not self.service.heartbeat_run(run.id, run.attempts):
            raise AttemptLostError(f"{run.id} attempt {run.attempts} is no longer active")

    def _execute(self, run: Run) -> ExecutionArtifact:
        run_out = self.config.out_dir / run.job_id / run.id / f"attempt-{run.attempts}"
        run_out.mkdir(parents=True, exist_ok=False)
        manifest = self.service.get_job(run.job_id).manifest
        pins = None
        if manifest and manifest.inputs_version is not None:
            inputs = self.service.config.inputs_dir / run.job_id
            task_path, agent_config, pins = resolve_run_inputs(inputs, manifest, run)
        else:
            task_path = find_task(self.service.config.tasks_dir, run.task_id)
            agent_config = self.config.agent_config
        command = [
            self.config.python,
            "-m", "evalkit", "run",
            "--task", str(task_path),
            "--repeat-index", str(run.repeat_index + 1),
            "--agent", run.agent,
            "--config", str(agent_config),
            "--out", str(run_out),
            "--seed", str(run.seed),
            "--prune",
        ]
        if pins or run.dataset:
            command.extend(["--dataset", run.dataset or ""])
        self._check_attempt(run)
        logger.info("running %s", " ".join(command))
        try:
            proc = self.runner(command, self.service.config.root, self.config.timeout_seconds)
        except subprocess.TimeoutExpired as exc:
            return ExecutionArtifact(
                returncode=-1,
                stdout=str(exc.stdout or ""),
                stderr=str(exc.stderr or ""),
                error="worker_timeout",
            )
        artifact = ExecutionArtifact(returncode=proc.returncode, stdout=proc.stdout or "", stderr=proc.stderr or "")
        (run_out / "worker.log").write_text(
            f"{artifact.stdout}\n--- stderr ---\n{artifact.stderr}",
            encoding="utf-8",
        )
        # evalkit creates one immediate child directory per execution. Ignore
        # files inside the candidate's workspace and all previous attempts.
        records = list(run_out.glob("*/run-record.json"))
        if len(records) != 1:
            artifact.error = "worker_multiple_records" if records else "worker_no_record"
            return artifact
        record_path = records[0]
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            artifact.error = f"worker_bad_record: {exc}"
            return artifact
        outcome = str(record.get("outcome") or "")
        if proc.returncode and not (proc.returncode == 2 and outcome == "service_error"):
            artifact.error = "worker_process_failed"
            return artifact
        if pins:
            if record.get("input_manifest_sha256") != pins["task_sha256"]:
                artifact.error = "worker_task_snapshot_mismatch"
                return artifact
            record["frozen_inputs"] = pins
            write_json(record_path, record)
        artifact.run_dir = record_path.parent
        artifact.outcome = outcome
        if isinstance(record.get("task_score"), (int, float)):
            artifact.task_score = float(record["task_score"])
        artifact.error_text = str((record.get("agent_result") or {}).get("start_error") or "")
        return artifact

    def _postprocess(self, run: Run) -> tuple[list[str], list[str]]:
        """Run the enabled postprocessors while this attempt owns the run."""
        if not run.run_dir:
            return [], ["missing run_dir"]
        run_dir = (self.service.config.root / run.run_dir).resolve()
        commands: dict[str, list[str]] = {}
        errors: list[str] = []
        if self.config.postprocess and self.config.judge_config and self.config.judge_config.is_file():
            commands["judge"] = ["run", "--run", str(run_dir), "--config", str(self.config.judge_config)]
        if self.config.scorecard:
            commands["scorecard"] = ["--run", str(run_dir), "--out", str(run_dir)]
        for name, args in commands.items():
            self._check_attempt(run)
            command = [self.config.python, "-m", "evalkit", name, *args]
            try:
                proc = self.runner(command, self.service.config.root, self.config.timeout_seconds)
            except AttemptLostError:
                raise
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name} error: {exc}")
                payload = {"error": str(exc)}
            else:
                if proc.returncode == 0:
                    continue
                errors.append(f"{name} exit={proc.returncode}")
                payload = {"exit": proc.returncode, "stderr": (proc.stderr or "")[-1000:]}
            self.service.add_event(
                f"run.{name}_failed", job_id=run.job_id, run_id=run.id, attempt=run.attempts, payload=payload,
            )
        return list(commands), errors

    def _finish(self, run: Run, artifact: ExecutionArtifact) -> WorkerResult:
        if artifact.run_dir is None:
            error = artifact.error or "worker_no_record"
            updated = self.service.transition_run(
                run.id,
                RunState.FAILED,
                attempt=run.attempts,
                error_class=error,
                message=artifact.stderr[-1000:] if artifact.stderr else error,
                event_type="run.worker_failed",
                event_payload={"error": error},
            )
            return WorkerResult(updated, updated.state.value, returncode=artifact.returncode, error=error)

        run_dir = str(artifact.run_dir.relative_to(self.service.config.root)) if artifact.run_dir.is_relative_to(self.service.config.root) else str(artifact.run_dir)
        outcome = artifact.outcome or ""
        score = artifact.task_score
        # Classification is generic: outcome + adapter-provided text, never agent id.
        info = self.error_policy.classify(outcome, artifact.error_text) if outcome in {
            "service_error", "agent_error", "error", "timeout", "invalid_evaluator"
        } else self.error_policy.classify("ok", "")
        if info.state == "blocked":
            updated = self.service.transition_run(
                run.id,
                RunState.BLOCKED,
                attempt=run.attempts,
                run_dir=run_dir,
                score=score,
                outcome=outcome,
                error_class=info.error_class,
                message=artifact.error_text[-1000:] if artifact.error_text else outcome,
                event_type="run.blocked",
                event_payload={
                    "code": info.code,
                    "error_class": info.error_class,
                    "retryable": info.retryable,
                    "cooldown_seconds": info.cooldown_seconds,
                    "requires_action": info.requires_action,
                    "message": info.message[-1000:],
                },
                agent_block=info,
            )
            return WorkerResult(updated, updated.state.value, score=score, outcome=outcome, run_dir=run_dir, returncode=artifact.returncode, error=info.error_class)

        if info.state == "failed":
            updated = self.service.transition_run(
                run.id,
                RunState.FAILED,
                attempt=run.attempts,
                run_dir=run_dir,
                score=score,
                outcome=outcome,
                error_class=info.error_class,
                message=info.message[-1000:] if info.message else outcome,
                event_type="run.failed",
                event_payload={"code": info.code, "error_class": info.error_class, "message": info.message[-1000:]},
            )
            return WorkerResult(updated, updated.state.value, score=score, outcome=outcome, run_dir=run_dir, returncode=artifact.returncode, error=info.error_class)

        updated = self.service.transition_run(
            run.id,
            RunState.VERIFYING,
            attempt=run.attempts,
            run_dir=run_dir,
            score=score,
            outcome=outcome,
        )
        judge_enabled = bool(self.config.postprocess and self.config.judge_config and self.config.judge_config.is_file())
        if judge_enabled:
            updated = self.service.transition_run(run.id, RunState.JUDGING, attempt=run.attempts)
        _, errors = self._postprocess(updated)
        updated = self.service.transition_run(run.id, RunState.SCORED, attempt=run.attempts, score=score, outcome=outcome)
        return WorkerResult(
            updated,
            updated.state.value,
            score=score,
            outcome=outcome,
            run_dir=run_dir,
            returncode=artifact.returncode,
            error="; ".join(errors) if errors else None,
        )

    def run_once(self) -> WorkerResult | None:
        run = self.service.claim_next_run(self.worker_id)
        if run is None:
            return None
        logger.info("claimed %s (%s/%s seed=%s)", run.id, run.agent, run.task_id, run.seed)
        try:
            with self._heartbeat(run):
                try:
                    artifact = self._execute(run)
                except AttemptLostError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    updated = self.service.transition_run(
                        run.id, RunState.FAILED, attempt=run.attempts, error_class="worker_error",
                        message=str(exc), event_type="run.worker_failed", event_payload={"error": str(exc)},
                    )
                    return WorkerResult(updated, updated.state.value, error=str(exc))
                return self._finish(run, artifact)
        except AttemptLostError:
            logger.info("discarded result for %s attempt %s", run.id, run.attempts)
            return WorkerResult(self.service.get_run(run.id), "attempt_lost", error="attempt_lost")

    def run_drain(self, max_runs: int | None = None) -> list[WorkerResult]:
        limit = max_runs if max_runs is not None else self.config.max_runs
        results: list[WorkerResult] = []
        while limit is None or len(results) < limit:
            result = self.run_once()
            if result is None:
                break
            results.append(result)
        return results

    def run_forever(self, poll_interval: float | None = None) -> None:
        interval = poll_interval if poll_interval is not None else self.config.poll_interval
        while True:
            result = self.run_once()
            if result is None:
                time.sleep(interval)
