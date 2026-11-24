"""Persist and resolve the inputs shared by every run of a submitted job."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from evalkit.loader import load_task
from evalkit.util import read_json, sha256_tree, write_json

from .models import AgentCapabilities, AgentSnapshot, JobManifest, Run


def hash_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def task_resources(resources: list[str], axis: str, category: str) -> set[str]:
    required = set(resources)
    if axis == "performance" or category == "performance":
        required.add("perf")
    return required


def freeze_agents(inputs: Path, agents: dict[str, dict[str, Any]]) -> dict[str, AgentSnapshot]:
    write_json(inputs / "agents.json", {"agents": agents})
    return {
        agent: AgentSnapshot(
            config_hash=hash_json(data),
            model=data.get("model") or None,
            reasoning_effort=data.get("reasoning_effort") or None,
            capabilities=AgentCapabilities.model_validate(data.get("capabilities") or {}),
        )
        for agent, data in agents.items()
    }


def freeze_task(inputs: Path, source: Path, task_id: str, dataset: str) -> tuple[str, list[str]]:
    tasks_dir = inputs / "tasks"
    tasks_dir.mkdir(exist_ok=True)
    staging = tasks_dir / "pending"
    shutil.copytree(source, staging)
    task = load_task(staging)
    if task.id != task_id:
        raise ValueError(f"task id changed during submission: {task_id}")
    # Absolute and parent-relative asset paths must not escape to the live source.
    for spec in [task.spec, *task.datasets.values(), task.scoring]:
        for key in ("prompt_file", "fixtures_dir", "rubric_file", "custom_scorer"):
            value = spec.get(key)
            if value and not (staging / value).resolve().is_relative_to(staging):
                raise ValueError(f"{task_id}: {key} points outside the task pack: {value}")
    staging.rename(tasks_dir / task.task_hash)
    metadata = dict(task.spec.get("metadata") or {})
    metadata.update(task.datasets.get(dataset or "default", {}).get("metadata") or {})
    resources = task_resources(metadata.get("resources") or [], task.axis, task.category)
    return task.task_hash, sorted(resources)


def resolve_run_inputs(inputs: Path, manifest: JobManifest, run: Run) -> tuple[Path, Path, dict[str, str]]:
    if manifest.inputs_version != 1:
        raise ValueError(f"unsupported job inputs version: {manifest.inputs_version}")
    task_hash = manifest.tasks[run.task_id]
    task_path = inputs / "tasks" / task_hash
    agent_config = inputs / "agents.json"
    agent_hash = manifest.agents[run.agent].config_hash
    if not task_path.is_dir() or sha256_tree(task_path) != task_hash:
        raise ValueError(f"snapshot missing or changed for task {run.task_id}")
    if hash_json(read_json(agent_config)["agents"][run.agent]) != agent_hash:
        raise ValueError(f"snapshot changed for agent {run.agent}")
    return task_path, agent_config, {"task_sha256": task_hash, "agent_config_sha256": agent_hash}
