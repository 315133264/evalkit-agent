from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from .adapters import build_prompt, capture_version, load_agents, run_agent
from .loader import apply_dataset, load_recorded_task, load_task
from .models import AgentConfig, TaskPack
from .scoring import score_run
from .util import (
    ensure_dir,
    expand_placeholders,
    host_environment,
    now_iso,
    read_json,
    run_process,
    sanitize_id,
    sha256_tree,
    write_json,
)
from .verifier import run_verifiers


@dataclass
class RunOptions:
    task_path: Path
    agent_id: str
    config_path: Path
    out_dir: Path
    repeat_index: int = 1
    no_verify: bool = False
    timeout_override: float | None = None
    outcome_override: str | None = None
    assistance: str = "none"
    notes: str = ""
    seed: int | None = None
    dataset: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    keep_workspace: bool = True
    prune_workspace: bool = False


def _resolve_seed(seed: int | None) -> int | None:
    """Use the explicit seed, then EVALKIT_SEED, then none (unseeded)."""
    if seed is not None:
        return int(seed)
    env_seed = os.environ.get("EVALKIT_SEED")
    if env_seed is None or env_seed.strip() == "":
        return None
    try:
        return int(env_seed)
    except ValueError as exc:
        raise ValueError(f"EVALKIT_SEED must be an integer, got {env_seed!r}") from exc


def _resolve_dataset(task: TaskPack, dataset: str | None) -> tuple[TaskPack, str | None]:
    """Resolve EVALKIT_DATASET, then apply the named dataset variant."""
    requested = dataset if dataset is not None else os.environ.get("EVALKIT_DATASET")
    return apply_dataset(task, requested)


def _resolve(task: TaskPack, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else task.root / path


def _copy_fixtures(task: TaskPack, workspace: Path) -> None:
    fixtures_value = task.spec.get("fixtures_dir")
    if not fixtures_value:
        ensure_dir(workspace)
        return
    fixtures = _resolve(task, str(fixtures_value))
    if not fixtures.is_dir():
        raise FileNotFoundError(f"fixtures_dir not found: {fixtures}")
    shutil.copytree(fixtures, workspace, dirs_exist_ok=True)


def _run_setup(
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    *,
    seed: int | None = None,
    dataset: str | None = None,
) -> list[dict[str, Any]]:
    setup = task.spec.get("setup") or []
    if not isinstance(setup, list):
        return []
    logs_dir = ensure_dir(run_dir / "logs")
    context = {
        "workspace": str(workspace),
        "run_dir": str(run_dir),
        "task_dir": str(task.root),
        "output": str(run_dir / "output"),
    }
    results: list[dict[str, Any]] = []
    for index, raw in enumerate(setup):
        command = expand_placeholders(raw, context)
        setup_env: dict[str, str] = {}
        if seed is not None:
            setup_env["EVALKIT_SEED"] = str(seed)
        if dataset is not None:
            setup_env["EVALKIT_DATASET"] = dataset
        result = run_process(
            command,
            cwd=workspace,
            env=setup_env,
            timeout=300,
            shell=isinstance(command, str),
        )
        log_path = logs_dir / f"setup-{index + 1}.log"
        log_path.write_text(
            f"$ {result.get('command')}\n\n[stdout]\n{result.get('stdout', '')}\n[stderr]\n{result.get('stderr', '')}\n",
            encoding="utf-8",
        )
        results.append(
            {
                "command": result.get("command"),
                "exit_code": result.get("exit_code"),
                "timed_out": bool(result.get("timed_out")),
                "elapsed_seconds": result.get("elapsed_seconds"),
                "log_path": str(log_path),
            }
        )
    return results


def _status_from_agent(agent_result: dict[str, Any]) -> str:
    if agent_result.get("start_error"):
        return "service_error"
    if agent_result.get("timed_out"):
        return "timeout"
    return "completed"


def resolve_task_agent(agent: AgentConfig, task: TaskPack) -> tuple[AgentConfig, dict[str, Any]]:
    requested_model = task.models.get(agent.id)
    requested_effort = task.reasoning_effort_overrides.get(agent.id)
    info: dict[str, Any] = {
        "requested_model": requested_model,
        "requested_reasoning_effort": requested_effort,
        "base_model": agent.model,
        "base_reasoning_effort": agent.reasoning_effort,
        "applied": False,
        "ignored_reason": None,
        "effective_model": agent.model,
        "effective_reasoning_effort": agent.reasoning_effort,
    }
    if not requested_model and not requested_effort:
        return agent, info
    if not agent.model_controllable:
        info["ignored_reason"] = "agent does not expose model/effort control"
        return agent, info
    effective = replace(
        agent,
        model=requested_model or agent.model,
        reasoning_effort=requested_effort or agent.reasoning_effort,
    )
    info.update(
        {
            "applied": True,
            "effective_model": effective.model,
            "effective_reasoning_effort": effective.reasoning_effort,
        }
    )
    return effective, info


def prune_run_artifacts(run_dir: Path, workspace: Path) -> None:
    for name in ("node_modules", "dist", ".vite"):
        target = workspace / name
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
    codex_home = run_dir / "codex-home"
    if codex_home.is_dir() and not codex_home.is_symlink():
        for name in ("cache", "plugins", "log", "sessions"):
            target = codex_home / name
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
        for name in ("history.jsonl", "auth.json"):
            (codex_home / name).unlink(missing_ok=True)


def run_task(options: RunOptions) -> dict[str, Any]:
    task = load_task(options.task_path)
    agents = load_agents(options.config_path)
    if options.agent_id not in agents:
        raise KeyError(f"agent not found in config: {options.agent_id}")
    agent = agents[options.agent_id]
    agent, model_override = resolve_task_agent(agent, task)
    agent_version = capture_version(agent)
    seed = _resolve_seed(options.seed)
    task, dataset = _resolve_dataset(task, options.dataset)

    timestamp = now_iso().replace(":", "").replace("-", "").replace("T", "-").split("+")[0]
    run_id = sanitize_id(f"{task.id}-{agent.id}-{timestamp}-{uuid4().hex[:4]}-r{options.repeat_index}")
    run_dir = ensure_dir(options.out_dir.resolve() / run_id)
    workspace = ensure_dir(run_dir / "workspace")
    logs_dir = ensure_dir(run_dir / "logs")
    output_dir = ensure_dir(run_dir / "output")

    _copy_fixtures(task, workspace)
    setup_results = _run_setup(task, workspace, run_dir, seed=seed, dataset=dataset)
    setup_failed = any(item.get("exit_code") not in (0, None) for item in setup_results)
    workspace_hash_before = sha256_tree(workspace)

    started_at = now_iso()
    agent_result: dict[str, Any] = {}
    if options.outcome_override in ("access_blocked", "unsupported_configuration"):
        agent_result = {
            "command": None,
            "exit_code": None,
            "timed_out": False,
            "elapsed_seconds": 0.0,
            "stdout_path": None,
            "stderr_path": None,
            "prompt_path": None,
            "skipped": True,
        }
    else:
        agent_result = run_agent(
            agent,
            task,
            workspace,
            run_dir,
            logs_dir,
            timeout_override=options.timeout_override,
            seed=seed,
            dataset=dataset,
        )
    stopped_at = now_iso()
    workspace_hash_after = sha256_tree(workspace)

    manual_pending = bool(agent_result.get("manual"))
    if manual_pending:
        verification = {
            "checks": [],
            "metrics": {},
            "media": {},
            "manual_required": True,
            "commands": [],
            "errors": ["manual run pending: place deliverables in workspace and run evalkit verify"],
            "verification_error": False,
        }
    elif options.no_verify:
        verification = {
            "checks": [],
            "metrics": {},
            "media": {},
            "manual_required": False,
            "commands": [],
            "errors": ["verification skipped by --no-verify"],
            "verification_error": False,
        }
    else:
        verification = run_verifiers(task, workspace, run_dir, seed=seed, dataset=dataset)

    manual_scores: dict[str, Any] = {}
    manual_path = run_dir / "manual-scores.json"
    if manual_path.is_file():
        manual_scores = read_json(manual_path)

    score = score_run(
        task,
        verification,
        manual_scores=manual_scores,
        timed_out=bool(agent_result.get("timed_out")),
        meta={"run_id": run_id, "agent_id": agent.id, "task_id": task.id},
    )

    outcome = score["state"]
    if manual_pending:
        outcome = "awaiting_review"
    elif setup_failed:
        outcome = "invalid_evaluator"
    elif agent_result.get("start_error"):
        outcome = "service_error"
    elif verification.get("verification_error") and not verification.get("checks"):
        outcome = "invalid_evaluator"
    elif options.outcome_override:
        outcome = options.outcome_override

    task_score = score["task_score"]
    task_pass = score["task_pass"]
    if outcome in ("access_blocked", "unsupported_configuration", "awaiting_review") or (
        outcome in ("invalid_evaluator", "service_error")
        and (setup_failed or not verification.get("checks"))
    ):
        task_score = None
        task_pass = None

    record: dict[str, Any] = {
        "schema_version": "0.2",
        "run_id": run_id,
        "config_id": agent.config_id,
        "candidate": agent.name,
        "track": agent.track,
        "task_id": task.id,
        "task_title": task.title,
        "task_version": task.version,
        "category": task.category,
        "axis": task.axis,
        "task_points": task.points,
        "media_floor": task.media_floor,
        "advanced": task.advanced,
        "scored_only": task.scored_only,
        "repeat_index": options.repeat_index,
        "seed": seed,
        "dataset": dataset,
        "input_manifest_sha256": task.task_hash,
        "grader_version": "evalkit-0.1",
        "environment_id": host_environment().get("hostname"),
        "workspace_hash_before": workspace_hash_before,
        "workspace_hash_after": workspace_hash_after,
        "db_rows_before": None,
        "db_rows_after": None,
        "started_at": started_at,
        "stopped_at": stopped_at,
        "time_limit_seconds": task.time_limit_seconds,
        "agent_timeout_seconds": options.timeout_override
        if options.timeout_override is not None
        else (task.time_limit_seconds + agent.timeout_grace_seconds if task.time_limit_seconds > 0 else None),
        "elapsed_seconds": agent_result.get("elapsed_seconds"),
        "first_green_seconds": None,
        "approval_wait_seconds": 0,
        "observable_queue_seconds": None,
        "outcome": outcome,
        "task_pass": task_pass,
        "task_score": task_score,
        "critical_failures": score["critical_failures"],
        "assistance": options.assistance,
        "human_actions": {
            "approval_count": 0,
            "technical_hint_count": 0,
            "takeover_count": 0,
            "active_minutes": 0,
            "waiting_seconds": 0,
            "notes": "",
        },
        "acceptance": score["breakdown"],
        "task_metrics": score["metrics"],
        "media": score["media"],
        "blind_scores": [],
        "maintainability_1_to_5": None,
        "cost": {
            "currency": None,
            "known_total": None,
            "estimate_type": "unknown",
            "model_cost": None,
            "media_cost": None,
            "subagent_cost": None,
            "other_cost": None,
            "unknown_components": [],
            "subscription_usage_notes": None,
        },
        "artifacts": {
            "task_pack": str(task.root),
            "workspace": str(workspace),
            "prompt_path": agent_result.get("prompt_path"),
            "agent_stdout_path": agent_result.get("stdout_path"),
            "agent_stderr_path": agent_result.get("stderr_path"),
            "verification_path": str(run_dir / "verification.json"),
            "score_path": str(run_dir / "score.json"),
            "final_output_paths": [str(path) for path in sorted(output_dir.rglob("*")) if path.is_file()],
        },
        "actual_models": [agent.model] if agent.model else [],
        "model_observed": agent.model,
        "model_source": (
            "task_override"
            if model_override.get("applied") and model_override.get("requested_model")
            else ("configured" if agent.model else "product_default")
        ),
        "model_override": model_override,
        "reasoning_effort": agent.reasoning_effort,
        "model_drift": None,
        "task_repeats": task.repeats,
        "agent_version": agent_version,
        "agent_config": {
            "id": agent.id,
            "name": agent.name,
            "model": agent.model,
            "reasoning_effort": agent.reasoning_effort,
            "model_controllable": agent.model_controllable,
            "model_override": model_override,
            "prompt_mode": agent.prompt_mode,
            "command": agent.command,
            "shell": agent.shell,
            "track": agent.track,
            "isolation": agent.isolation,
        },
        "sandbox": {
            "mode": agent.isolation.get("mode")
            or ("root-hide" if agent.builtin in ("arana", "zcode-ui") else "none"),
            "network": agent.isolation.get("network", "open"),
            "isolated_home": bool(agent.isolation.get("isolated_home", False)),
        },
        "subagent_count": None,
        "failure_reason": None,
        "environment_limitations": None,
        "invalidated_reason": None,
        "supersedes_run_id": None,
        "manual_pending": manual_pending,
        "setup": setup_results,
        "agent_result": agent_result,
        "notes": options.notes,
    }

    write_json(run_dir / "verification.json", verification)
    write_json(run_dir / "score.json", score)
    write_json(run_dir / "run-record.json", record)
    (run_dir / "prompt.md").write_text(build_prompt(task, workspace, run_dir, run_id), encoding="utf-8")
    if options.prune_workspace:
        prune_run_artifacts(run_dir, workspace)
    return record


def run_suite(
    suite_path: Path,
    tasks_dir: Path,
    agent_id: str,
    config_path: Path,
    out_dir: Path,
    *,
    repeats: int | None = None,
    no_verify: bool = False,
    outcome_override: str | None = None,
    prune_workspace: bool = False,
    stop_on_service_error: bool = True,
    seed: int | None = None,
    dataset: str | None = None,
) -> list[dict[str, Any]]:
    from .loader import find_task

    suite = read_json(suite_path)
    task_ids = suite.get("tasks")
    if not isinstance(task_ids, list) or not task_ids:
        raise ValueError("suite must contain a non-empty tasks array")
    suite_repeats = repeats if repeats is not None else suite.get("repeats")
    records: list[dict[str, Any]] = []
    stopped = False
    for task_id in task_ids:
        task_path = find_task(tasks_dir, str(task_id))
        task = load_task(task_path)
        repeat_count = int(suite_repeats if suite_repeats is not None else task.repeats)
        for repeat_index in range(1, repeat_count + 1):
            record = run_task(
                RunOptions(
                    task_path=task_path,
                    agent_id=agent_id,
                    config_path=config_path,
                    out_dir=out_dir,
                    repeat_index=repeat_index,
                    no_verify=no_verify,
                    outcome_override=outcome_override,
                    prune_workspace=prune_workspace,
                    seed=seed,
                    dataset=dataset,
                )
            )
            records.append(record)
            if stop_on_service_error and record.get("outcome") == "service_error":
                stopped = True
                break
        if stopped:
            break
    return records


def rescore_run(run_dir: Path, *, outcome_override: str | None = None) -> dict[str, Any]:
    record_path = run_dir / "run-record.json"
    record = read_json(record_path)
    task, _dataset = load_recorded_task(record, fallback_dataset=os.environ.get("EVALKIT_DATASET"))
    verification = read_json(run_dir / "verification.json")
    manual_path = run_dir / "manual-scores.json"
    manual_scores = read_json(manual_path) if manual_path.is_file() else {}
    score = score_run(
        task,
        verification,
        manual_scores=manual_scores,
        timed_out=record.get("outcome") == "timeout",
        meta={"run_id": record.get("run_id"), "agent_id": record.get("config_id"), "task_id": task.id},
    )
    record["task_score"] = score["task_score"]
    record["task_pass"] = score["task_pass"]
    record["outcome"] = outcome_override or score["state"]
    record["critical_failures"] = score["critical_failures"]
    record["acceptance"] = score["breakdown"]
    record["task_metrics"] = score["metrics"]
    record["media"] = score["media"]
    if outcome_override in ("access_blocked", "unsupported_configuration"):
        record["task_score"] = None
        record["task_pass"] = None
    write_json(run_dir / "score.json", score)
    write_json(record_path, record)
    return record


def verify_run(run_dir: Path, *, outcome_override: str | None = None) -> dict[str, Any]:
    """Run verification on an existing manual/--no-verify run, then score it."""
    record_path = run_dir / "run-record.json"
    record = read_json(record_path)
    workspace = record.get("artifacts", {}).get("workspace")
    if not workspace:
        raise FileNotFoundError(f"workspace not recorded in {record_path}")
    task, dataset = load_recorded_task(record, fallback_dataset=os.environ.get("EVALKIT_DATASET"))
    verification = run_verifiers(task, Path(workspace), run_dir, seed=record.get("seed"), dataset=dataset)
    write_json(run_dir / "verification.json", verification)

    manual_path = run_dir / "manual-scores.json"
    manual_scores = read_json(manual_path) if manual_path.is_file() else {}
    score = score_run(
        task,
        verification,
        manual_scores=manual_scores,
        timed_out=record.get("outcome") == "timeout",
        meta={"run_id": record.get("run_id"), "agent_id": record.get("config_id"), "task_id": task.id},
    )
    outcome = outcome_override or score["state"]
    record["outcome"] = outcome
    record["task_score"] = score["task_score"]
    record["task_pass"] = score["task_pass"]
    record["critical_failures"] = score["critical_failures"]
    record["acceptance"] = score["breakdown"]
    record["task_metrics"] = score["metrics"]
    record["media"] = score["media"]
    record["manual_pending"] = False
    record["artifacts"]["final_output_paths"] = [
        str(path) for path in sorted((run_dir / "output").rglob("*")) if path.is_file()
    ]
    if outcome in ("access_blocked", "unsupported_configuration", "awaiting_review"):
        record["task_score"] = None
        record["task_pass"] = None
    write_json(run_dir / "score.json", score)
    write_json(record_path, record)
    return record
