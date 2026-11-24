from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from .models import (
    AXES,
    CATEGORIES,
    PASS_RULES,
    SCORING_STRATEGIES,
    VERIFICATION_MODES,
    RubricItem,
    TaskPack,
)
from .util import read_json, sha256_tree

DATASET_KEYS = {
    "title",
    "description",
    "points",
    "time_limit_seconds",
    "fixtures_dir",
    "prompt_file",
    "setup",
    "metadata",
}


class TaskValidationError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


def _resolve(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def _require(mapping: dict[str, Any], key: str, errors: list[str], prefix: str = "") -> Any:
    if key not in mapping or mapping[key] in (None, ""):
        errors.append(f"{prefix}{key} is required")
        return None
    return mapping[key]


def _load_rubric(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        rubric = read_json(path)
    except FileNotFoundError:
        errors.append(f"rubric file not found: {path}")
        return {"items": []}
    except json.JSONDecodeError as exc:
        errors.append(f"rubric is not valid JSON: {path}: {exc}")
        return {"items": []}
    if not isinstance(rubric, dict) or not isinstance(rubric.get("items"), list):
        errors.append("rubric must be an object with an items array")
        return {"items": []}
    return rubric


def _validate_rubric_items(rubric: dict[str, Any], errors: list[str]) -> list[RubricItem]:
    items: list[RubricItem] = []
    seen: set[str] = set()
    for index, raw in enumerate(rubric.get("items", [])):
        prefix = f"rubric.items[{index}]."
        if not isinstance(raw, dict):
            errors.append(f"{prefix} must be an object")
            continue
        item_id = _require(raw, "id", errors, prefix)
        title = _require(raw, "title", errors, prefix)
        if not item_id or not title:
            continue
        if item_id in seen:
            errors.append(f"{prefix}id is duplicated: {item_id}")
            continue
        seen.add(item_id)
        weight = raw.get("weight", 1)
        if not isinstance(weight, (int, float)) or weight < 0:
            errors.append(f"{prefix}weight must be a non-negative number")
            weight = 0
        kind = str(raw.get("kind", "check"))
        if kind not in ("check", "quality"):
            errors.append(f"{prefix}kind must be 'check' or 'quality'")
        items.append(
            RubricItem(
                id=str(item_id),
                title=str(title),
                required=bool(raw.get("required", False)),
                weight=float(weight),
                description=str(raw.get("description", "")),
                verifier_key=str(raw["verifier_key"]) if raw.get("verifier_key") else None,
                manual=bool(raw.get("manual", False)),
                kind=kind,
            )
        )
    if not items:
        errors.append("rubric must contain at least one item")
    return items


def apply_dataset(task: TaskPack, dataset: str | None) -> tuple[TaskPack, str | None]:
    """Apply a named dataset variant from task.json without reading the environment."""
    datasets = task.datasets
    name = str(dataset) if dataset not in (None, "") else None
    if name is None:
        if "default" not in datasets:
            return task, None
        name = "default"
    if name not in datasets:
        available = ", ".join(sorted(datasets)) or "none"
        raise ValueError(f"dataset not found for task {task.id}: {name} (available: {available})")

    overrides = datasets[name]
    merged = dict(task.spec)
    for key in (
        "title",
        "description",
        "points",
        "time_limit_seconds",
        "fixtures_dir",
        "setup",
        "metadata",
    ):
        if key in overrides:
            if key == "metadata" and isinstance(overrides[key], dict):
                merged[key] = {**dict(task.spec.get("metadata") or {}), **overrides[key]}
            else:
                merged[key] = overrides[key]
    prompt = task.prompt
    if "prompt_file" in overrides:
        prompt_path = _resolve(task.root, str(overrides["prompt_file"]))
        prompt = prompt_path.read_text(encoding="utf-8")
        merged["prompt_file"] = str(overrides["prompt_file"])
    return replace(task, spec=merged, prompt=prompt), name


def load_task(path: Path) -> TaskPack:
    root = path.parent if path.is_file() else path
    root = root.resolve()
    spec_path = root / "task.json" if root.is_dir() else path
    if not spec_path.exists():
        raise TaskValidationError([f"task.json not found: {spec_path}"])

    errors: list[str] = []
    try:
        spec = read_json(spec_path)
    except json.JSONDecodeError as exc:
        raise TaskValidationError([f"task.json is not valid JSON: {exc}"]) from exc
    if not isinstance(spec, dict):
        raise TaskValidationError(["task.json must be an object"])

    _require(spec, "schema_version", errors)
    task_id = _require(spec, "id", errors)
    _require(spec, "version", errors)
    category = _require(spec, "category", errors)
    _require(spec, "title", errors)
    _require(spec, "time_limit_seconds", errors)
    _require(spec, "prompt_file", errors)
    _require(spec, "verification", errors)
    _require(spec, "scoring", errors)

    if task_id and not isinstance(task_id, str):
        errors.append("id must be a string")
    if category and category not in CATEGORIES:
        errors.append(f"category must be one of {', '.join(CATEGORIES)}")
    axis = spec.get("axis", category)
    if axis and axis not in AXES:
        errors.append(f"axis must be one of {', '.join(AXES)}")

    time_limit = spec.get("time_limit_seconds")
    if not isinstance(time_limit, int) or time_limit < 0:
        errors.append("time_limit_seconds must be a non-negative integer")

    repeats = spec.get("repeats", 1)
    if not isinstance(repeats, int) or repeats < 1:
        errors.append("repeats must be a positive integer")

    for field in ("models", "reasoning_effort"):
        value = spec.get(field, {})
        if value and not isinstance(value, dict):
            errors.append(f"{field} must be an object mapping agent id to a string")
        elif isinstance(value, dict):
            for agent_id, model in value.items():
                if not isinstance(agent_id, str) or not agent_id:
                    errors.append(f"{field} keys must be non-empty agent ids")
                if not isinstance(model, str) or not model.strip():
                    errors.append(f"{field}.{agent_id} must be a non-empty string")

    points = spec.get("points", 0)
    if not isinstance(points, (int, float)) or points < 0:
        errors.append("points must be a non-negative number")

    prompt = ""
    prompt_file = spec.get("prompt_file")
    if prompt_file:
        prompt_path = _resolve(root, str(prompt_file))
        if not prompt_path.is_file():
            errors.append(f"prompt file not found: {prompt_path}")
        else:
            prompt = prompt_path.read_text(encoding="utf-8")

    fixtures_dir = spec.get("fixtures_dir")
    if fixtures_dir:
        fixtures_path = _resolve(root, str(fixtures_dir))
        if not fixtures_path.is_dir():
            errors.append(f"fixtures_dir not found: {fixtures_path}")

    verification = spec.get("verification")
    if isinstance(verification, dict):
        mode = verification.get("mode", "command")
        if mode not in VERIFICATION_MODES:
            errors.append(f"verification.mode must be one of {', '.join(VERIFICATION_MODES)}")
        if mode in ("command", "composite"):
            commands = verification.get("commands")
            if not isinstance(commands, list) or not commands:
                errors.append("verification.commands must be a non-empty array for command/composite mode")
            else:
                for index, command in enumerate(commands):
                    prefix = f"verification.commands[{index}]."
                    if not isinstance(command, dict):
                        errors.append(f"{prefix} must be an object")
                        continue
                    if not command.get("command"):
                        errors.append(f"{prefix}command is required")
                    timeout = command.get("timeout_seconds", 300)
                    if not isinstance(timeout, (int, float)) or timeout <= 0:
                        errors.append(f"{prefix}timeout_seconds must be positive")
    elif verification is not None:
        errors.append("verification must be an object")

    scoring = spec.get("scoring")
    rubric_file = "rubric.json"
    if isinstance(scoring, dict):
        strategy = scoring.get("strategy", "weighted")
        if strategy not in SCORING_STRATEGIES:
            errors.append(f"scoring.strategy must be one of {', '.join(SCORING_STRATEGIES)}")
        rubric_file = str(scoring.get("rubric_file", "rubric.json"))
        pass_rule = scoring.get("pass_rule", "all_required")
        if pass_rule not in PASS_RULES:
            errors.append(f"scoring.pass_rule must be one of {', '.join(PASS_RULES)}")
        if pass_rule == "threshold" and not isinstance(scoring.get("threshold"), (int, float)):
            errors.append("scoring.threshold is required when pass_rule is threshold")
        if strategy == "custom":
            custom = scoring.get("custom_scorer")
            if not custom:
                errors.append("scoring.custom_scorer is required when strategy is custom")
            elif not _resolve(root, str(custom)).is_file():
                errors.append(f"custom scorer not found: {_resolve(root, str(custom))}")
    elif scoring is not None:
        errors.append("scoring must be an object")

    rubric = _load_rubric(_resolve(root, rubric_file), errors)
    rubric_items = _validate_rubric_items(rubric, errors)

    media = spec.get("media", {})
    if media and not isinstance(media, dict):
        errors.append("media must be an object")

    setup = spec.get("setup", [])
    if setup and not isinstance(setup, list):
        errors.append("setup must be an array")

    datasets = spec.get("datasets", {})
    if datasets and not isinstance(datasets, dict):
        errors.append("datasets must be an object mapping name to overrides")
    elif isinstance(datasets, dict):
        for name, raw in datasets.items():
            prefix = f"datasets.{name}."
            if not isinstance(name, str) or not name.strip():
                errors.append("datasets keys must be non-empty strings")
                continue
            if not isinstance(raw, dict):
                errors.append(f"{prefix}must be an object")
                continue
            unknown = sorted(set(raw) - DATASET_KEYS)
            if unknown:
                errors.append(f"{prefix}unsupported keys: {', '.join(unknown)}")
            if "fixtures_dir" in raw:
                if not isinstance(raw["fixtures_dir"], str) or not raw["fixtures_dir"]:
                    errors.append(f"{prefix}fixtures_dir must be a non-empty string")
                elif not _resolve(root, raw["fixtures_dir"]).is_dir():
                    errors.append(f"{prefix}fixtures_dir not found: {_resolve(root, raw['fixtures_dir'])}")
            if "prompt_file" in raw:
                if not isinstance(raw["prompt_file"], str) or not raw["prompt_file"]:
                    errors.append(f"{prefix}prompt_file must be a non-empty string")
                elif not _resolve(root, raw["prompt_file"]).is_file():
                    errors.append(f"{prefix}prompt_file not found: {_resolve(root, raw['prompt_file'])}")
            if "title" in raw and not isinstance(raw["title"], str):
                errors.append(f"{prefix}title must be a string")
            if "description" in raw and not isinstance(raw["description"], str):
                errors.append(f"{prefix}description must be a string")
            if "metadata" in raw and not isinstance(raw["metadata"], dict):
                errors.append(f"{prefix}metadata must be an object")
            if "points" in raw and (not isinstance(raw["points"], (int, float)) or raw["points"] < 0):
                errors.append(f"{prefix}points must be a non-negative number")
            if "time_limit_seconds" in raw and (
                not isinstance(raw["time_limit_seconds"], int) or raw["time_limit_seconds"] < 0
            ):
                errors.append(f"{prefix}time_limit_seconds must be a non-negative integer")
            if "setup" in raw and raw["setup"] and not isinstance(raw["setup"], list):
                errors.append(f"{prefix}setup must be an array")

    if errors:
        raise TaskValidationError([f"{root}: {error}" for error in errors])

    return TaskPack(
        root=root,
        spec=spec,
        prompt=prompt,
        rubric=rubric,
        rubric_items=rubric_items,
        task_hash=sha256_tree(root),
    )


def load_recorded_task(
    record: dict[str, Any], *, fallback_dataset: str | None = None,
) -> tuple[TaskPack, str | None]:
    path = (record.get("artifacts") or {}).get("task_pack")
    if not path:
        raise FileNotFoundError("run-record.json has no artifacts.task_pack")
    task = load_task(Path(path))
    dataset = record.get("dataset")
    pins = record.get("frozen_inputs")
    if pins is not None:
        if task.task_hash != pins["task_sha256"]:
            raise ValueError(f"recorded task snapshot changed: {task.id}")
    elif dataset is None:
        dataset = fallback_dataset
    return apply_dataset(task, dataset)


def list_task_paths(tasks_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for task_file in sorted(tasks_dir.rglob("task.json")):
        relative = task_file.relative_to(tasks_dir)
        if any(part.startswith(("_", ".")) for part in relative.parts):
            continue
        paths.append(task_file.parent)
    return paths


def find_task(tasks_dir: Path, task_id: str) -> Path:
    matches: list[Path] = []
    for path in list_task_paths(tasks_dir):
        try:
            if load_task(path).id == task_id:
                matches.append(path)
        except TaskValidationError:
            continue
    if not matches:
        raise FileNotFoundError(f"task id not found under {tasks_dir}: {task_id}")
    if len(matches) > 1:
        raise ValueError(f"task id is duplicated: {task_id}: {', '.join(str(path) for path in matches)}")
    return matches[0]


def validate_tasks(tasks_dir: Path) -> list[tuple[Path, list[str]]]:
    results: list[tuple[Path, list[str]]] = []
    for path in list_task_paths(tasks_dir):
        try:
            load_task(path)
            results.append((path, []))
        except TaskValidationError as exc:
            results.append((path, exc.errors))
    return results


def validate_suites(suites_dir: Path, tasks_dir: Path) -> list[tuple[Path, list[str]]]:
    """Validate suite JSON files and ensure every task id exists."""
    task_ids: set[str] = set()
    for path in list_task_paths(tasks_dir):
        try:
            task_ids.add(load_task(path).id)
        except TaskValidationError:
            continue
    results: list[tuple[Path, list[str]]] = []
    for path in sorted(Path(suites_dir).glob("*.json")):
        errors: list[str] = []
        try:
            spec = read_json(path)
        except json.JSONDecodeError as exc:
            results.append((path, [f"invalid JSON: {exc}"]))
            continue
        if not isinstance(spec, dict):
            results.append((path, ["suite must be an object"]))
            continue
        if not spec.get("id"):
            errors.append("missing id")
        tasks = spec.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            errors.append("tasks must be a non-empty array")
        else:
            if len(set(tasks)) != len(tasks):
                errors.append("duplicate task ids")
            for task_id in tasks:
                if task_id not in task_ids:
                    errors.append(f"unknown task id: {task_id}")
        repeats = spec.get("repeats")
        if repeats is not None and (not isinstance(repeats, int) or repeats < 1):
            errors.append("repeats must be a positive integer or null")
        results.append((path, errors))
    return results
