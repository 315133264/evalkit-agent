"""Core service logic for evald."""
from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from evalkit import __version__ as evalkit_version
from evalkit.loader import TaskValidationError

from . import __version__ as service_version
from .config import ServiceConfig
from .errors import ErrorInfo
from .inputs import freeze_agents, freeze_task, hash_json, task_resources
from .db import init_db, json_dumps, json_loads, session
from .models import (
    AgentCapabilities,
    AgentState,
    Catalog,
    CatalogAgent,
    CatalogSuite,
    CatalogTask,
    Event,
    CalibrationSummary,
    CalibrationTrack,
    CompatibilityResult,
    Job,
    JobCounts,
    JobCreate,
    JobManifest,
    JobProgress,
    JobState,
    Run,
    RunState,
)


class EvaldError(Exception):
    pass


class NotFoundError(EvaldError):
    pass


class ConflictError(EvaldError):
    pass


class AttemptLostError(ConflictError):
    """The run was requeued, canceled, finished, or claimed again."""


class EvaldValidationError(EvaldError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


RUN_COUNT_GROUPS = {
    RunState.QUEUED: "queued",
    RunState.RUNNING: "running",
    RunState.VERIFYING: "running",
    RunState.JUDGING: "running",
    RunState.SCORED: "scored",
    RunState.FAILED: "failed",
    RunState.BLOCKED: "blocked",
    RunState.CANCELED: "canceled",
}

EXECUTING = {RunState.RUNNING, RunState.VERIFYING, RunState.JUDGING}
TERMINAL = {RunState.SCORED, RunState.FAILED, RunState.CANCELED}

ALLOWED_TRANSITIONS = {
    RunState.QUEUED: {RunState.RUNNING, RunState.BLOCKED, RunState.CANCELED},
    RunState.RUNNING: {RunState.VERIFYING, RunState.SCORED, RunState.FAILED, RunState.BLOCKED, RunState.CANCELED},
    RunState.VERIFYING: {RunState.JUDGING, RunState.SCORED, RunState.FAILED},
    RunState.JUDGING: {RunState.SCORED, RunState.FAILED},
    RunState.FAILED: {RunState.QUEUED, RunState.CANCELED},
    RunState.BLOCKED: {RunState.QUEUED, RunState.CANCELED},
    RunState.CANCELED: {RunState.QUEUED},
    RunState.SCORED: set(),
}


class EvaldService:
    def __init__(self, config: ServiceConfig):
        self.config = config
        self._tasks_cache: dict[str, CatalogTask] | None = None
        self._task_paths: dict[str, list[Path]] = {}

    def init(self) -> None:
        self.config.db_path.parent.mkdir(parents=True, exist_ok=True)
        init_db(self.config.db_path)

    # ---- catalog -------------------------------------------------
    def _agents(self, path: Path | None = None) -> dict[str, dict[str, Any]]:
        path = path or self.config.agents_config
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise EvaldValidationError(f"agent config not found: {path}") from exc
        agents = data.get("agents")
        if not isinstance(agents, dict) or not agents:
            raise EvaldValidationError("agent config must contain a non-empty agents object")
        return agents

    def _task_map(self, *, refresh: bool = False) -> dict[str, CatalogTask]:
        if self._tasks_cache is not None and not refresh:
            return self._tasks_cache
        found: dict[str, CatalogTask] = {}
        paths: dict[str, list[Path]] = {}
        root = self.config.tasks_dir
        if root and root.is_dir():
            for path in sorted(root.rglob("task.json")):
                if any(part.startswith(("_", ".")) for part in path.relative_to(root).parts):
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                task_id = str(data.get("id") or "")
                if not task_id or task_id == "replace-me":
                    continue
                metadata = data.get("metadata") or {}
                paths.setdefault(task_id, []).append(path.parent)
                found[task_id] = CatalogTask(
                    id=task_id,
                    title=str(data.get("title") or task_id),
                    category=str(data.get("category") or ""),
                    axis=str(data.get("axis") or ""),
                    time_limit_seconds=int(data.get("time_limit_seconds") or 0),
                    resources=[str(x) for x in (metadata.get("resources") or [])],
                )
        self._tasks_cache = found
        self._task_paths = paths
        return found

    def _load_suite(self, name: str) -> CatalogSuite:
        root = self.config.suites_dir
        if root is None or not root.is_dir():
            raise EvaldValidationError(f"suite directory not found: {root}")
        candidates: list[Path] = []
        direct = root / f"{name}.json"
        if direct.is_file():
            candidates.append(direct)
        else:
            candidates.extend(sorted(root.glob("*.json")))
        for path in candidates:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if path.stem != name and str(data.get("id") or "") != name:
                continue
            tasks = data.get("tasks")
            if not isinstance(tasks, list) or not tasks:
                raise EvaldValidationError(f"suite has no tasks: {path}")
            task_ids = [str(x) for x in tasks]
            if len(task_ids) != len(set(task_ids)):
                raise EvaldValidationError(f"suite has duplicate tasks: {path}")
            known = self._task_map(refresh=True)
            missing = [task for task in task_ids if task not in known]
            if missing:
                raise EvaldValidationError(f"suite {data.get('id', path.stem)} references unknown tasks: {', '.join(missing)}")
            return CatalogSuite(
                id=str(data.get("id") or path.stem),
                description=str(data.get("description") or ""),
                tasks=task_ids,
                path=str(path.relative_to(self.config.root)),
            )
        raise EvaldValidationError(f"unknown suite: {name}")

    def catalog(self) -> Catalog:
        suites: list[CatalogSuite] = []
        root = self.config.suites_dir
        if root and root.is_dir():
            for path in sorted(root.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    tasks = [str(x) for x in (data.get("tasks") or [])]
                except Exception:
                    continue
                if not tasks:
                    continue
                suites.append(
                    CatalogSuite(
                        id=str(data.get("id") or path.stem),
                        description=str(data.get("description") or ""),
                        tasks=tasks,
                        path=str(path.relative_to(self.config.root)),
                    )
                )
        agents = []
        for agent_id, cfg in sorted(self._agents().items()):
            caps = cfg.get("capabilities") or {}
            agents.append(
                CatalogAgent(
                    id=agent_id,
                    name=str(cfg.get("name") or agent_id),
                    model=str(cfg.get("model") or "") or None,
                    controllable=bool(cfg.get("model_controllable", True)),
                    capabilities=AgentCapabilities.model_validate(caps),
                )
            )
        return Catalog(
            suites=suites,
            agents=agents,
            tasks=sorted(self._task_map().values(), key=lambda item: item.id),
        )

    # ---- manifest / versions ------------------------------------
    def _freeze_inputs(
        self, inputs: Path, suite: CatalogSuite, agents: dict[str, dict[str, Any]], dataset: str, created_at: str,
    ) -> JobManifest:
        snapshots = freeze_agents(inputs, agents)
        task_hashes: dict[str, str] = {}
        resources: dict[str, list[str]] = {}
        for task_id in suite.tasks:
            sources = self._task_paths[task_id]
            if len(sources) != 1:
                raise EvaldValidationError(f"task id is duplicated: {task_id}")
            try:
                task_hashes[task_id], resources[task_id] = freeze_task(inputs, sources[0], task_id, dataset)
            except (OSError, TaskValidationError, ValueError) as exc:
                raise EvaldValidationError(f"cannot snapshot task {task_id}: {exc}") from exc
        config_hash = hash_json(
            {
                "agents": {agent: snap.config_hash for agent, snap in snapshots.items()},
                "scheduler": self.config.scheduler,
            }
        )
        suite_hash = hash_json({"suite": suite.id, "tasks": task_hashes})
        return JobManifest(
            inputs_version=1,
            task_resources=resources,
            framework_version=evalkit_version,
            service_version=service_version,
            suite_id=suite.id,
            suite_hash=suite_hash,
            dataset=dataset or None,
            tasks=task_hashes,
            agents=snapshots,
            config_hash=config_hash,
            created_at=created_at,
        )

    def _write_manifest(self, job: Job) -> None:
        if not job.manifest:
            return
        path = self.config.db_path.parent / "manifests" / f"{job.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(job.manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def check_compatibility(self, job_ids: list[str], require_same_agent_configs: bool = False) -> CompatibilityResult:
        jobs = [self.get_job(job_id) for job_id in job_ids]
        return self.compare_jobs(jobs, require_same_agent_configs)

    @staticmethod
    def compare_jobs(jobs: list[Job], require_same_agent_configs: bool = False) -> CompatibilityResult:
        reasons: list[str] = []
        if len(jobs) < 2:
            return CompatibilityResult(comparable=False, reasons=["at least two jobs required"], jobs=[])
        manifests = [job.manifest for job in jobs]
        if any(manifest is None for manifest in manifests):
            reasons.append("one or more jobs have no manifest snapshot")
        else:
            base = manifests[0]
            assert base is not None
            for manifest in manifests[1:]:
                assert manifest is not None
                if manifest.framework_version != base.framework_version:
                    reasons.append("framework_version differs")
                if manifest.suite_id != base.suite_id:
                    reasons.append("suite differs")
                if (manifest.dataset or "") != (base.dataset or ""):
                    reasons.append("dataset differs")
                if manifest.tasks != base.tasks:
                    reasons.append("task hashes differ")
                if require_same_agent_configs and manifest.config_hash != base.config_hash:
                    reasons.append("agent config hash differs")
        summary = [
            {
                "id": job.id,
                "suite": job.manifest.suite_id if job.manifest else None,
                "dataset": job.manifest.dataset if job.manifest else None,
                "framework_version": job.manifest.framework_version if job.manifest else None,
                "config_hash": job.manifest.config_hash if job.manifest else None,
                "task_count": len(job.manifest.tasks) if job.manifest else 0,
            }
            for job in jobs
        ]
        return CompatibilityResult(comparable=not reasons, reasons=sorted(set(reasons)), jobs=summary)

    def get_job_progress(self, job_id: str, recent_limit: int = 20) -> JobProgress:
        [job], runs = self.report_snapshot([job_id])
        counts = job.counts
        completed = counts.scored + counts.failed + counts.canceled
        percent = round(completed / counts.total * 100, 1) if counts.total else 0.0
        now = datetime.now(timezone.utc)
        elapsed = 0.0
        if job.started_at:
            try:
                start = datetime.fromisoformat(job.started_at)
                end = datetime.fromisoformat(job.finished_at) if job.finished_at else now
                elapsed = max(0.0, (end - start).total_seconds())
            except ValueError:
                elapsed = 0.0
        agent_stats: dict[str, dict[str, Any]] = {
            agent: {"runs": 0, "queued": 0, "running": 0, "scored": 0, "failed": 0, "blocked": 0, "scores": []}
            for agent in job.agents
        }
        task_ids = list(job.manifest.tasks) if job.manifest else sorted({run.task_id for run in runs})
        task_stats: dict[str, dict[str, Any]] = {
            task: {"runs": 0, "queued": 0, "running": 0, "scored": 0, "failed": 0, "blocked": 0, "scores": []}
            for task in task_ids
        }
        terminal_rows: list[dict[str, Any]] = []
        for run in runs:
            group = RUN_COUNT_GROUPS.get(run.state, "running")
            for stats, key in ((agent_stats.setdefault(run.agent, {"runs": 0, "queued": 0, "running": 0, "scored": 0, "failed": 0, "blocked": 0, "scores": []}), run.agent),
                               (task_stats.setdefault(run.task_id, {"runs": 0, "queued": 0, "running": 0, "scored": 0, "failed": 0, "blocked": 0, "scores": []}), run.task_id)):
                stats["runs"] += 1
                if group in {"queued", "running", "scored", "failed", "blocked"}:
                    stats[group] += 1
                if run.state == RunState.SCORED and run.score is not None:
                    stats["scores"].append(run.score)
            if run.state in {RunState.SCORED, RunState.FAILED, RunState.CANCELED}:
                terminal_rows.append(
                    {
                        "id": run.id,
                        "task_id": run.task_id,
                        "agent": run.agent,
                        "seed": run.seed,
                        "state": run.state.value,
                        "score": run.score,
                        "outcome": run.outcome,
                        "error_class": run.error_class,
                        "finished_at": run.finished_at,
                    }
                )
        for stats in list(agent_stats.values()) + list(task_stats.values()):
            scores = stats.pop("scores")
            stats["mean_score"] = round(sum(scores) / len(scores), 2) if scores else None
        terminal_rows.sort(key=lambda item: item.get("finished_at") or "", reverse=True)
        return JobProgress(
            job_id=job.id,
            state=job.state,
            total=counts.total,
            queued=counts.queued,
            running=counts.running,
            scored=counts.scored,
            failed=counts.failed,
            blocked=counts.blocked,
            canceled=counts.canceled,
            percent=percent,
            terminal=job.state in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELED},
            started_at=job.started_at,
            elapsed_seconds=round(elapsed, 1),
            by_agent=agent_stats,
            by_task=task_stats,
            recent=terminal_rows[: max(1, recent_limit)],
        )

    def active_job_progress(self, limit: int = 50) -> list[JobProgress]:
        jobs = self.list_jobs(limit=limit)
        return [
            self.get_job_progress(job.id, recent_limit=5)
            for job in jobs
            if job.state in {JobState.QUEUED, JobState.RUNNING, JobState.BLOCKED}
        ]

    def calibration_summary(self) -> CalibrationSummary:
        base = self.config.calibration_dir
        manifest_path = base / "manifest.json" if base else None
        packets: list[dict[str, Any]] = []
        if manifest_path and manifest_path.is_file():
            try:
                packets = json.loads(manifest_path.read_text(encoding="utf-8")).get("packets") or []
            except Exception:
                packets = []
        by_track: dict[str, CalibrationTrack] = {}
        total = labeled = in_progress = 0
        for packet in packets:
            cid = str(packet.get("calibration_id") or "")
            track = str(packet.get("track") or "code")
            item = by_track.setdefault(track, CalibrationTrack())
            item.total += 1
            total += 1
            label_path = base / "labels" / f"{cid}.json" if base else None
            if not label_path or not label_path.is_file():
                continue
            try:
                label = json.loads(label_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if label.get("overall") is not None and label.get("recommendation"):
                item.labeled += 1
                labeled += 1
            else:
                item.in_progress += 1
                in_progress += 1
        return CalibrationSummary(
            total=total,
            labeled=labeled,
            in_progress=in_progress,
            by_track=by_track,
            url=self.config.calibration_url,
        )

    # ---- submit / query -----------------------------------------
    def submit_job(self, payload: JobCreate | dict[str, Any]) -> tuple[Job, bool]:
        req = payload if isinstance(payload, JobCreate) else JobCreate.model_validate(payload)
        with ExitStack() as cleanup:
            with session(self.config.db_path) as conn:
                conn.execute("BEGIN IMMEDIATE")
                if req.idempotency_key:
                    row = conn.execute(
                        "SELECT * FROM jobs WHERE idempotency_key = ?",
                        (req.idempotency_key,),
                    ).fetchone()
                    if row:
                        return self._job_from_row(conn, row), False
                suite = self._load_suite(req.suite)
                agents_cfg = self._agents(self.config.execution_agents_config)
                agents = list(dict.fromkeys(req.agents))
                if len(agents) != len(req.agents):
                    raise EvaldValidationError("agents contains duplicates")
                unknown_agents = [agent for agent in agents if agent not in agents_cfg]
                if unknown_agents:
                    raise EvaldValidationError(f"unknown agents: {', '.join(unknown_agents)}")
                seeds = list(dict.fromkeys(req.seeds))
                if len(seeds) != len(req.seeds):
                    raise EvaldValidationError("seeds contains duplicates")
                for seed in seeds:
                    if not isinstance(seed, int) or seed < 0:
                        raise EvaldValidationError("seeds must be non-negative integers")
                dataset = req.dataset or ""
                created_at = utc_now()
                job_id = f"job_{created_at[:10].replace('-', '')}_{uuid.uuid4().hex[:8]}"
                total_runs = len(suite.tasks) * len(agents) * len(seeds) * req.repeats
                inputs = self.config.inputs_dir / job_id
                inputs.mkdir(mode=0o700, parents=True)
                cleanup.callback(shutil.rmtree, inputs)
                manifest = self._freeze_inputs(
                    inputs, suite, {agent: agents_cfg[agent] for agent in agents}, dataset, created_at,
                )
                conn.execute(
                    """
                    INSERT INTO jobs(
                        id, state, suite, dataset, agents_json, seeds_json, repeats,
                        priority, note, idempotency_key, total_runs, manifest_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        JobState.QUEUED.value,
                        suite.id,
                        dataset,
                        json_dumps(agents),
                        json_dumps(seeds),
                        req.repeats,
                        req.priority,
                        req.note,
                        req.idempotency_key,
                        total_runs,
                        json_dumps(manifest.model_dump(mode="json")),
                        created_at,
                    ),
                )
                index = 0
                for task_id in suite.tasks:
                    for agent in agents:
                        for seed in seeds:
                            for repeat_index in range(req.repeats):
                                run_id = f"run_{job_id}_{index:04d}"
                                conn.execute(
                                    """
                                    INSERT INTO runs(
                                        id, job_id, task_id, agent, seed, repeat_index,
                                        dataset, state, attempts, created_at
                                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                                    """,
                                    (
                                        run_id,
                                        job_id,
                                        task_id,
                                        agent,
                                        seed,
                                        repeat_index,
                                        dataset,
                                        RunState.QUEUED.value,
                                        created_at,
                                    ),
                                )
                                index += 1
                self._add_event(
                    conn,
                    "job.submitted",
                    job_id=job_id,
                    payload={
                        "suite": suite.id,
                        "agents": agents,
                        "seeds": seeds,
                        "dataset": dataset or None,
                        "repeats": req.repeats,
                        "total_runs": total_runs,
                    },
                )
                row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                job = self._job_from_row(conn, row)
                cleanup.callback((inputs.parent.parent / f"{job.id}.json").unlink, missing_ok=True)
                self._write_manifest(job)
            cleanup.pop_all()
        return job, True

    def _counts(self, conn: sqlite3.Connection, job_id: str, total_runs: int) -> JobCounts:
        counts = JobCounts(total=total_runs)
        rows = conn.execute(
            "SELECT state, COUNT(*) AS count FROM runs WHERE job_id = ? GROUP BY state",
            (job_id,),
        ).fetchall()
        for row in rows:
            state = RunState(row["state"])
            group = RUN_COUNT_GROUPS.get(state)
            if group:
                setattr(counts, group, getattr(counts, group) + int(row["count"]))
        return counts

    def _job_from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Job:
        counts = self._counts(conn, row["id"], int(row["total_runs"]))
        manifest_data = json_loads(row["manifest_json"], None) if "manifest_json" in row.keys() and row["manifest_json"] else None
        manifest = JobManifest.model_validate(manifest_data) if manifest_data else None
        return Job(
            id=row["id"],
            state=JobState(row["state"]),
            suite=row["suite"],
            dataset=row["dataset"] or None,
            agents=json_loads(row["agents_json"], []),
            seeds=json_loads(row["seeds_json"], []),
            repeats=int(row["repeats"]),
            priority=int(row["priority"]),
            note=row["note"],
            idempotency_key=row["idempotency_key"],
            total_runs=int(row["total_runs"]),
            counts=counts,
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            error=row["error"],
            manifest=manifest,
        )

    def _run_from_row(self, row: sqlite3.Row) -> Run:
        return Run(
            id=row["id"],
            job_id=row["job_id"],
            task_id=row["task_id"],
            agent=row["agent"],
            seed=int(row["seed"]),
            repeat_index=int(row["repeat_index"]),
            dataset=row["dataset"] or None,
            state=RunState(row["state"]),
            run_dir=row["run_dir"],
            score=float(row["score"]) if row["score"] is not None else None,
            outcome=row["outcome"],
            error_class=row["error_class"],
            attempts=int(row["attempts"]),
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            heartbeat_at=row["heartbeat_at"] if "heartbeat_at" in row.keys() else None,
        )

    def get_job(self, job_id: str) -> Job:
        with session(self.config.db_path) as conn:
            return self._get_job(conn, job_id)

    def _get_job(self, conn: sqlite3.Connection, job_id: str) -> Job:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise NotFoundError(f"job not found: {job_id}")
        return self._job_from_row(conn, row)

    def report_snapshot(self, job_ids: list[str]) -> tuple[list[Job], list[Run]]:
        """Read the selected jobs and every planned run in one SQLite snapshot."""
        if not job_ids:
            raise EvaldValidationError("select at least one job for the report")
        jobs: list[Job] = []
        runs: list[Run] = []
        with session(self.config.db_path) as conn:
            conn.execute("BEGIN")
            for job_id in dict.fromkeys(job_ids):
                jobs.append(self._get_job(conn, job_id))
                rows = conn.execute("SELECT * FROM runs WHERE job_id = ? ORDER BY id", (job_id,))
                runs.extend(self._run_from_row(row) for row in rows)
        return jobs, runs

    def list_jobs(self, state: str | None = None, limit: int = 100) -> list[Job]:
        query = "SELECT * FROM jobs"
        params: list[Any] = []
        if state:
            query += " WHERE state = ?"
            params.append(state)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        with session(self.config.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._job_from_row(conn, row) for row in rows]

    def get_run(self, run_id: str) -> Run:
        with session(self.config.db_path) as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                raise NotFoundError(f"run not found: {run_id}")
            return self._run_from_row(row)

    def list_runs(
        self,
        job_id: str | None = None,
        state: str | None = None,
        agent: str | None = None,
        task: str | None = None,
        limit: int = 500,
    ) -> list[Run]:
        clauses: list[str] = []
        params: list[Any] = []
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if state:
            clauses.append("state = ?")
            params.append(state)
        if agent:
            clauses.append("agent = ?")
            params.append(agent)
        if task:
            clauses.append("task_id = ?")
            params.append(task)
        query = "SELECT * FROM runs"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at ASC, id ASC LIMIT ?"
        params.append(max(1, min(limit, 5000)))
        with session(self.config.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._run_from_row(row) for row in rows]

    # ---- scheduler ----------------------------------------------
    def _task_resources(self, task_id: str) -> set[str]:
        task = self._task_map().get(task_id)
        return task_resources(task.resources, task.axis, task.category) if task else set()

    def _scheduling_inputs(
        self, agent: str, task_id: str, manifest: JobManifest | None,
    ) -> tuple[AgentCapabilities, set[str]]:
        if manifest is not None and manifest.inputs_version is not None:
            caps = manifest.agents[agent].capabilities
            return caps, set(caps.resources).union(manifest.task_resources[task_id])
        # Jobs submitted before input snapshots used the live catalog.
        cfg = self._agents().get(agent) or {}
        caps = AgentCapabilities.model_validate(cfg.get("capabilities") or {})
        return caps, set(caps.resources).union(self._task_resources(task_id))

    def _resource_capacity(self, resource: str) -> int:
        config = self.config.scheduler.get("resources") or {}
        item = config.get(resource) or {}
        return max(1, int(item.get("capacity", self.config.scheduler.get("default_capacity", 1))))

    def _state_is_blocked(self, state: AgentState) -> bool:
        if state.state == "auth_blocked":
            return True
        if not state.blocked_until:
            return False
        try:
            return datetime.fromisoformat(state.blocked_until) > datetime.now(timezone.utc)
        except ValueError:
            return True

    def _row_to_agent_state(self, row: sqlite3.Row) -> AgentState:
        return AgentState(
            agent=row["agent"],
            state=row["state"],
            blocked_until=row["blocked_until"],
            reason=row["reason"],
            error_class=row["error_class"],
            updated_at=row["updated_at"],
        )

    def _agent_state_conn(self, conn: sqlite3.Connection, agent: str) -> AgentState:
        row = conn.execute("SELECT * FROM agent_state WHERE agent = ?", (agent,)).fetchone()
        if not row:
            return AgentState(agent=agent, state="ready", updated_at=utc_now())
        state = self._row_to_agent_state(row)
        if state.state in {"quota_blocked", "cooldown"} and not self._state_is_blocked(state):
            return AgentState(agent=agent, state="ready", updated_at=state.updated_at)
        return state

    def _require_known_agent(self, conn: sqlite3.Connection, agent: str) -> None:
        # A submitted run keeps its candidate even if the catalog later changes.
        if conn.execute("SELECT 1 FROM runs WHERE agent = ? LIMIT 1", (agent,)).fetchone():
            return
        if agent not in self._agents():
            raise NotFoundError(f"unknown agent: {agent}")

    def agent_states(self) -> list[AgentState]:
        with session(self.config.db_path) as conn:
            rows = {row["agent"]: row for row in conn.execute("SELECT * FROM agent_state").fetchall()}
            states = []
            for agent in sorted(self._agents()):
                if agent in rows:
                    state = self._row_to_agent_state(rows[agent])
                    if state.state in {"quota_blocked", "cooldown"} and not self._state_is_blocked(state):
                        state = AgentState(agent=agent, state="ready", updated_at=state.updated_at)
                else:
                    state = AgentState(agent=agent, state="ready", updated_at=utc_now())
                states.append(state)
            return states

    def get_agent_state(self, agent: str) -> AgentState:
        with session(self.config.db_path) as conn:
            self._require_known_agent(conn, agent)
            return self._agent_state_conn(conn, agent)

    def block_agent(
        self,
        agent: str,
        *,
        error_class: str | None,
        cooldown_seconds: int = 0,
        requires_action: bool = False,
        reason: str = "",
    ) -> AgentState:
        with session(self.config.db_path) as conn:
            self._require_known_agent(conn, agent)
            return self._block_agent(conn, agent, error_class, cooldown_seconds, requires_action, reason)

    def _block_agent(
        self, conn: sqlite3.Connection, agent: str, error_class: str | None,
        cooldown_seconds: int, requires_action: bool, reason: str,
    ) -> AgentState:
        now = datetime.now(timezone.utc)
        if requires_action or error_class == "blocked_auth":
            state = "auth_blocked"
            until = None
        elif error_class == "blocked_quota":
            state = "quota_blocked"
            until = (now + timedelta(seconds=max(1, cooldown_seconds))).isoformat(timespec="seconds")
        else:
            state = "cooldown"
            until = (now + timedelta(seconds=max(1, cooldown_seconds))).isoformat(timespec="seconds") if cooldown_seconds else None
        blocked = AgentState(
            agent=agent, state=state, blocked_until=until, reason=reason[:1000],
            error_class=error_class, updated_at=now.isoformat(timespec="seconds"),
        )
        self._store_agent_state(conn, blocked)
        self._add_event(conn, "agent.blocked", payload={
            "agent": agent, "state": state, "blocked_until": until, "error_class": error_class,
            "requires_action": requires_action, "reason": reason[:1000],
        })
        return blocked

    def _store_agent_state(self, conn: sqlite3.Connection, state: AgentState) -> None:
        conn.execute(
            """
            INSERT INTO agent_state(agent, state, blocked_until, reason, error_class, updated_at)
            VALUES (:agent, :state, :blocked_until, :reason, :error_class, :updated_at)
            ON CONFLICT(agent) DO UPDATE SET
                state = excluded.state, blocked_until = excluded.blocked_until,
                reason = excluded.reason, error_class = excluded.error_class, updated_at = excluded.updated_at
            """,
            state.model_dump(),
        )

    def clear_agent(self, agent: str) -> AgentState:
        with session(self.config.db_path) as conn:
            self._require_known_agent(conn, agent)
            return self._clear_agent(conn, agent)

    def _clear_agent(self, conn: sqlite3.Connection, agent: str) -> AgentState:
        ready = AgentState(agent=agent, state="ready", updated_at=utc_now())
        self._store_agent_state(conn, ready)
        self._add_event(conn, "agent.cleared", payload={"agent": agent})
        return ready

    def _start_attempt(self, conn: sqlite3.Connection, run_id: str, now: str) -> None:
        # The caller has already selected a queued run under the SQLite write lock.
        conn.execute(
            """
            UPDATE runs SET state = 'running', attempts = attempts + 1,
                started_at = ?, heartbeat_at = ?, finished_at = NULL,
                run_dir = NULL, score = NULL, outcome = NULL, error_class = NULL
            WHERE id = ?
            """,
            (now, now, run_id),
        )

    def claim_next_run(self, worker_id: str = "worker") -> Run | None:
        """Atomically claim a run that satisfies agent/resource limits."""
        with session(self.config.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            candidates = conn.execute(
                """
                SELECT r.* FROM runs r
                JOIN jobs j ON j.id = r.job_id
                WHERE r.state = ?
                ORDER BY j.priority DESC, j.created_at ASC, r.created_at ASC, r.id ASC
                """,
                (RunState.QUEUED.value,),
            ).fetchall()
            if not candidates:
                return None
            running = conn.execute(
                "SELECT job_id, agent, task_id FROM runs WHERE state IN ('running','verifying','judging')"
            ).fetchall()
            manifests: dict[str, JobManifest | None] = {}

            def scheduling_inputs(row: sqlite3.Row) -> tuple[AgentCapabilities, set[str]]:
                job_id = row["job_id"]
                if job_id not in manifests:
                    raw = conn.execute("SELECT manifest_json FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
                    manifests[job_id] = JobManifest.model_validate_json(raw) if raw else None
                return self._scheduling_inputs(row["agent"], row["task_id"], manifests[job_id])

            agent_running: dict[str, int] = {}
            resource_usage: dict[str, int] = {}
            for row in running:
                agent_running[row["agent"]] = agent_running.get(row["agent"], 0) + 1
                _, resources = scheduling_inputs(row)
                for resource in resources:
                    resource_usage[resource] = resource_usage.get(resource, 0) + 1
            for row in candidates:
                agent = row["agent"]
                state = self._agent_state_conn(conn, agent)
                if self._state_is_blocked(state):
                    continue
                caps, resources = scheduling_inputs(row)
                max_concurrency = max(1, int(caps.max_concurrency))
                if agent_running.get(agent, 0) >= max_concurrency:
                    continue
                if any(resource_usage.get(resource, 0) >= self._resource_capacity(resource) for resource in resources):
                    continue
                self._start_attempt(conn, row["id"], utc_now())
                updated = conn.execute("SELECT * FROM runs WHERE id = ?", (row["id"],)).fetchone()
                self._add_event(
                    conn,
                    "run.claimed",
                    job_id=row["job_id"],
                    run_id=row["id"],
                    payload={
                        "worker_id": worker_id,
                        "attempt": updated["attempts"],
                        "agent": agent,
                        "resources": sorted(resources),
                    },
                )
                self._recompute_job_state(conn, row["job_id"])
                return self._run_from_row(updated)
        return None

    def heartbeat_run(self, run_id: str, attempt: int) -> bool:
        with session(self.config.db_path) as conn:
            cursor = conn.execute(
                "UPDATE runs SET heartbeat_at = ? "
                "WHERE id = ? AND attempts = ? AND state IN ('running','verifying','judging')",
                (utc_now(), run_id, attempt),
            )
            return cursor.rowcount == 1

    def recover_stale_runs(self, stale_seconds: int = 600) -> list[str]:
        """Requeue active runs whose workers stopped heartbeating."""
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max(1, stale_seconds))).isoformat(timespec="seconds")
        recovered: list[str] = []
        with session(self.config.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """
                SELECT id, job_id, attempts FROM runs
                WHERE state IN ('running','verifying','judging')
                  AND COALESCE(heartbeat_at, started_at, created_at) < ?
                """,
                (cutoff,),
            ).fetchall()
            for row in rows:
                conn.execute(
                    """
                    UPDATE runs SET state = ?, error_class = 'worker_lost',
                        heartbeat_at = NULL, started_at = NULL, finished_at = NULL,
                        run_dir = NULL, score = NULL, outcome = NULL
                    WHERE id = ?
                    """,
                    (RunState.QUEUED.value, row["id"]),
                )
                self._add_event(
                    conn,
                    "run.recovered",
                    job_id=row["job_id"],
                    run_id=row["id"],
                    payload={"reason": "stale heartbeat", "stale_seconds": stale_seconds, "attempt": row["attempts"]},
                )
                self._recompute_job_state(conn, row["job_id"])
                recovered.append(row["id"])
        return recovered

    def add_event(
        self,
        event_type: str,
        *,
        job_id: str | None = None,
        run_id: str | None = None,
        payload: dict[str, Any] | None = None,
        attempt: int | None = None,
    ) -> None:
        with session(self.config.db_path) as conn:
            if attempt is not None:
                if run_id is None:
                    raise ValueError("attempt requires a run_id")
                row = self._lock_run(conn, run_id, attempt)
                job_id = row["job_id"]
                payload = {**(payload or {}), "attempt": attempt}
            self._add_event(conn, event_type, job_id=job_id, run_id=run_id, payload=payload)

    def _lock_run(self, conn: sqlite3.Connection, run_id: str, attempt: int | None) -> sqlite3.Row:
        # Serialize the ownership check and all dependent writes with claim, cancel and recovery.
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise NotFoundError(f"run not found: {run_id}")
        if attempt is not None and (row["attempts"] != attempt or row["state"] not in EXECUTING):
            raise AttemptLostError(f"{run_id} attempt {attempt} is no longer active")
        return row

    # ---- state changes ------------------------------------------
    def cancel_job(self, job_id: str) -> Job:
        with session(self.config.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                raise NotFoundError(f"job not found: {job_id}")
            if row["state"] == JobState.COMPLETED.value:
                raise ConflictError("completed job cannot be canceled")
            if row["state"] == JobState.CANCELED.value:
                return self._job_from_row(conn, row)
            now = utc_now()
            conn.execute(
                "UPDATE runs SET state = ?, finished_at = ?, heartbeat_at = NULL "
                "WHERE job_id = ? AND state IN ('queued','running','verifying','judging','blocked')",
                (RunState.CANCELED.value, now, job_id),
            )
            conn.execute(
                "UPDATE jobs SET state = ?, finished_at = ? WHERE id = ?",
                (JobState.CANCELED.value, now, job_id),
            )
            self._add_event(conn, "job.canceled", job_id=job_id)
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._job_from_row(conn, row)

    def retry_run(self, run_id: str) -> Run:
        with session(self.config.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                raise NotFoundError(f"run not found: {run_id}")
            state = RunState(row["state"])
            if state not in {RunState.FAILED, RunState.BLOCKED, RunState.CANCELED}:
                raise ConflictError(f"run state {state.value} cannot be retried")
            conn.execute(
                """
                UPDATE runs SET state = ?, run_dir = NULL,
                    score = NULL, outcome = NULL, error_class = NULL,
                    started_at = NULL, finished_at = NULL, heartbeat_at = NULL
                WHERE id = ?
                """,
                (RunState.QUEUED.value, run_id),
            )
            conn.execute(
                "UPDATE jobs SET state = ?, started_at = NULL, finished_at = NULL, error = NULL "
                "WHERE id = ? AND state <> ?",
                (JobState.QUEUED.value, row["job_id"], JobState.RUNNING.value),
            )
            self._recompute_job_state(conn, row["job_id"])
            self._add_event(conn, "run.retried", job_id=row["job_id"], run_id=run_id, payload={"attempt": row["attempts"]})
            updated = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return self._run_from_row(updated)

    def transition_run(
        self,
        run_id: str,
        state: RunState | str,
        *,
        run_dir: str | None = None,
        score: float | None = None,
        outcome: str | None = None,
        error_class: str | None = None,
        message: str | None = None,
        attempt: int | None = None,
        event_type: str | None = None,
        event_payload: dict[str, Any] | None = None,
        agent_block: ErrorInfo | None = None,
    ) -> Run:
        new_state = state if isinstance(state, RunState) else RunState(state)
        with session(self.config.db_path) as conn:
            row = self._lock_run(conn, run_id, attempt)
            old_state = RunState(row["state"])
            if new_state not in ALLOWED_TRANSITIONS.get(old_state, set()):
                raise ConflictError(f"invalid run transition: {old_state.value} -> {new_state.value}")
            now = utc_now()
            started_at = row["started_at"]
            finished_at = row["finished_at"]
            if new_state == RunState.RUNNING:
                self._start_attempt(conn, run_id, now)
                started_at = now
                finished_at = None
            elif new_state in EXECUTING and not started_at:
                started_at = now
            if new_state in TERMINAL:
                finished_at = now
            if new_state == RunState.QUEUED:
                started_at = None
                finished_at = None
            conn.execute(
                """
                UPDATE runs SET state = ?, run_dir = COALESCE(?, run_dir),
                    score = COALESCE(?, score), outcome = COALESCE(?, outcome),
                    error_class = COALESCE(?, error_class),
                    started_at = ?, finished_at = ?
                WHERE id = ?
                """,
                (
                    new_state.value,
                    run_dir,
                    score,
                    outcome,
                    error_class,
                    started_at,
                    finished_at,
                    run_id,
                ),
            )
            updated = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            self._add_event(
                conn,
                "run.state",
                job_id=row["job_id"],
                run_id=run_id,
                payload={
                    "from": old_state.value, "to": new_state.value,
                    "message": message or "", "attempt": updated["attempts"],
                },
            )
            if event_type:
                self._add_event(
                    conn, event_type, job_id=row["job_id"], run_id=run_id,
                    payload={**(event_payload or {}), "attempt": updated["attempts"]},
                )
            if agent_block is not None:
                self._block_agent(
                    conn, row["agent"], agent_block.error_class, agent_block.cooldown_seconds,
                    agent_block.requires_action, agent_block.message or outcome or "",
                )
            elif attempt is not None and new_state == RunState.SCORED:
                self._clear_agent(conn, row["agent"])
            self._recompute_job_state(conn, row["job_id"])
            return self._run_from_row(updated)

    def _recompute_job_state(self, conn: sqlite3.Connection, job_id: str) -> None:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job or job["state"] == JobState.CANCELED.value:
            return
        counts = self._counts(conn, job_id, int(job["total_runs"]))
        active = counts.queued + counts.running
        if active:
            new_state = JobState.RUNNING if counts.running else JobState.QUEUED
        elif counts.blocked:
            new_state = JobState.BLOCKED
        elif counts.failed:
            new_state = JobState.FAILED
        elif counts.scored and counts.scored + counts.canceled == counts.total:
            new_state = JobState.COMPLETED
        elif counts.canceled == counts.total:
            new_state = JobState.CANCELED
        else:
            new_state = JobState(job["state"])
        now = utc_now()
        started_at = job["started_at"]
        finished_at = job["finished_at"]
        if new_state in {JobState.RUNNING, JobState.BLOCKED} and not started_at:
            started_at = now
        if new_state in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELED}:
            finished_at = now
        conn.execute(
            "UPDATE jobs SET state = ?, started_at = ?, finished_at = ? WHERE id = ?",
            (new_state.value, started_at, finished_at, job_id),
        )

    # ---- events -------------------------------------------------
    def _add_event(
        self,
        conn: sqlite3.Connection,
        event_type: str,
        *,
        job_id: str | None = None,
        run_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        conn.execute(
            "INSERT INTO events(job_id, run_id, type, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (job_id, run_id, event_type, json_dumps(payload or {}), utc_now()),
        )

    def list_events(self, job_id: str | None = None, limit: int = 500) -> list[Event]:
        query = "SELECT * FROM events"
        params: list[Any] = []
        if job_id:
            query += " WHERE job_id = ?"
            params.append(job_id)
        query += " ORDER BY id ASC LIMIT ?"
        params.append(max(1, min(limit, 5000)))
        with session(self.config.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
            return [
                Event(
                    id=int(row["id"]),
                    job_id=row["job_id"],
                    run_id=row["run_id"],
                    type=row["type"],
                    payload=json_loads(row["payload_json"], {}),
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    def health(self) -> dict[str, Any]:
        with session(self.config.db_path) as conn:
            jobs = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
            runs = conn.execute("SELECT COUNT(*) AS c FROM runs").fetchone()["c"]
        return {"ok": True, "db": str(self.config.db_path), "jobs": int(jobs), "runs": int(runs)}
