"""Generate both job reports from the runs accepted by the control plane."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from evalkit.report import write_report
from evalkit.tiers import write_tiers
from evalkit.util import read_json

from .models import Job, JobCounts, JobManifest, Run, RunState
from .service import RUN_COUNT_GROUPS, EvaldService, EvaldValidationError


def _check_jobs(jobs: list[Job]) -> None:
    if len(jobs) == 1:
        return
    comparison = EvaldService.compare_jobs(jobs)
    if not comparison.comparable:
        raise EvaldValidationError("incompatible report jobs: " + ", ".join(comparison.reasons))
    # Different candidates may be compared; a candidate appearing in several jobs
    # must correspond to one configuration, regardless of which other agents ran.
    hashes: dict[str, str] = {}
    for job in jobs:
        assert job.manifest is not None
        for agent in job.agents:
            snapshot = job.manifest.agents.get(agent)
            if not snapshot or not snapshot.config_hash:
                raise EvaldValidationError(f"{job.id}: missing config hash for agent {agent}")
            if hashes.setdefault(agent, snapshot.config_hash) != snapshot.config_hash:
                raise EvaldValidationError(f"incompatible report jobs: config hash differs for agent {agent}")


def _accepted_record(root: Path, run: Run, manifest: JobManifest | None) -> dict[str, Any]:
    if not run.run_dir:
        raise EvaldValidationError(f"{run.id}: scored run has no run_dir")
    path = root / run.run_dir / "run-record.json"
    try:
        record = read_json(path)
    except (OSError, ValueError) as exc:
        raise EvaldValidationError(f"{run.id}: cannot read {path}: {exc}") from exc
    if not isinstance(record, dict):
        raise EvaldValidationError(f"{run.id}: expected a JSON object in {path}")

    expected = {
        "config_id": run.agent, "task_id": run.task_id, "seed": run.seed,
        "repeat_index": run.repeat_index + 1, "task_score": run.score,
    }
    if run.outcome is not None:
        expected["outcome"] = run.outcome
    # evalkit resolves an unspecified dataset to "default" if the pack defines one.
    if run.dataset or record.get("dataset") not in (None, "default"):
        expected["dataset"] = run.dataset
    if manifest and manifest.inputs_version is not None:
        expected["run_id"] = path.parent.name
        attempt_dir = path.parent.parent
        if attempt_dir.name.startswith("attempt-") and attempt_dir.parts[-3:] != (
            run.job_id, run.id, f"attempt-{run.attempts}",
        ):
            raise EvaldValidationError(f"{run.id}: {path} belongs to a different execution attempt")
        task_hash = manifest.tasks.get(run.task_id)
        agent = manifest.agents.get(run.agent)
        if not task_hash or not agent or not agent.config_hash:
            raise EvaldValidationError(f"{run.id}: missing task or agent hash in the job manifest")
        expected["input_manifest_sha256"] = task_hash
        expected["frozen_inputs"] = {
            "task_sha256": task_hash, "agent_config_sha256": agent.config_hash,
        }
    for field, value in expected.items():
        if record.get(field) != value:
            raise EvaldValidationError(f"{run.id}: {field} in {path} differs from the accepted run")
    return record


def write_job_report(service: EvaldService, job_ids: list[str], out_dir: Path) -> dict[str, Any]:
    jobs, runs = service.report_snapshot(job_ids)
    _check_jobs(jobs)
    manifests = {job.id: job.manifest for job in jobs}
    counts = JobCounts().model_dump()
    planned: dict[str, Counter[str]] = defaultdict(Counter)
    records = []
    for run in runs:
        counts["total"] += 1
        counts[RUN_COUNT_GROUPS[run.state]] += 1
        planned[run.agent][run.task_id] += 1
        if run.state == RunState.SCORED:
            record = _accepted_record(service.config.root, run, manifests[run.job_id])
            if run.score is not None:
                records.append(record)
    observed = Counter(record["config_id"] for record in records)
    cohort = {
        "job_ids": list(manifests), "counts": counts, "samples": len(records),
        "by_agent": {
            agent: {"planned": sum(tasks.values()), "samples": observed[agent]}
            for agent, tasks in planned.items()
        },
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    # Render both views before replacing an earlier report.
    with TemporaryDirectory(dir=out_dir) as tmp:
        staged = Path(tmp)
        write_report(records, staged, cohort=cohort)
        write_tiers(records, service.config.tiers_config, staged, expected_samples=planned, cohort=cohort)
        artifacts = [(artifact, out_dir / artifact.name) for artifact in staged.iterdir()]
        for _, destination in artifacts:
            if destination.is_dir():
                raise EvaldValidationError(f"report output is a directory: {destination}")
        for artifact, destination in artifacts:
            artifact.replace(destination)
    return cohort
