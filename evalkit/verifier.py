from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

from .models import TaskPack
from .util import ensure_dir, expand_placeholders, run_process


class VerificationError(Exception):
    pass


def _read_result_file(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _parse_stdout(stdout: str) -> Any:
    text = stdout.strip()
    if not text:
        raise ValueError("verifier produced no stdout")
    return json.loads(text)


def _merge_check(target: list[dict[str, Any]], seen: set[str], raw: Any, source: str, errors: list[str]) -> None:
    if not isinstance(raw, dict):
        errors.append(f"{source}: each check must be an object")
        return
    check_id = raw.get("id")
    if not check_id:
        errors.append(f"{source}: check is missing id")
        return
    check_id = str(check_id)
    if check_id in seen:
        errors.append(f"{source}: duplicate check id {check_id}")
        return
    seen.add(check_id)
    target.append(
        {
            "id": check_id,
            "passed": bool(raw.get("passed", False)),
            "value": raw.get("value"),
            "evidence": raw.get("evidence"),
            "notes": raw.get("notes", ""),
        }
    )


def _merge_result(
    merged: dict[str, Any],
    seen_checks: set[str],
    result: Any,
    source: str,
    errors: list[str],
) -> None:
    if not isinstance(result, dict):
        errors.append(f"{source}: verifier result must be a JSON object")
        return
    checks = result.get("checks", [])
    if not isinstance(checks, list):
        errors.append(f"{source}: checks must be an array")
        checks = []
    for check in checks:
        _merge_check(merged["checks"], seen_checks, check, source, errors)

    metrics = result.get("metrics", {})
    if metrics is not None and not isinstance(metrics, dict):
        errors.append(f"{source}: metrics must be an object")
    elif metrics:
        merged["metrics"].update(metrics)

    media = result.get("media", {})
    if media is not None and not isinstance(media, dict):
        errors.append(f"{source}: media must be an object")
    elif media:
        merged["media"].update(media)

    if result.get("manual_required"):
        merged["manual_required"] = True


def run_verifiers(
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    *,
    seed: int | None = None,
    dataset: str | None = None,
) -> dict[str, Any]:
    verification = task.verification
    mode = verification.get("mode", "command")
    if mode == "manual":
        return {
            "checks": [],
            "metrics": {},
            "media": {},
            "manual_required": True,
            "commands": [],
            "errors": [],
            "verification_error": False,
        }

    commands = verification.get("commands", [])
    if not isinstance(commands, list) or not commands:
        raise VerificationError("verification.commands must be a non-empty array")

    output_dir = ensure_dir(run_dir / "output")
    logs_dir = ensure_dir(run_dir / "logs")
    context = {
        "workspace": str(workspace),
        "run_dir": str(run_dir),
        "task_dir": str(task.root),
        "output": str(output_dir),
    }

    merged: dict[str, Any] = {
        "checks": [],
        "metrics": {},
        "media": {},
        "manual_required": False,
        "commands": [],
        "errors": [],
        "verification_error": False,
    }
    seen_checks: set[str] = set()

    for index, raw_command in enumerate(commands):
        if not isinstance(raw_command, dict):
            merged["errors"].append(f"verification.commands[{index}] must be an object")
            continue
        name = str(raw_command.get("name", f"command-{index + 1}"))
        command = expand_placeholders(raw_command.get("command"), context)
        shell = bool(raw_command.get("shell", False))
        if isinstance(command, str) and not shell:
            command = shlex.split(command)
        cwd_mode = str(raw_command.get("cwd", "workspace"))
        cwd = task.root if cwd_mode == "task" else workspace
        timeout = float(raw_command.get("timeout_seconds", 300))
        env = {
            "EVAL_WORKSPACE": str(workspace),
            "EVAL_RUN_DIR": str(run_dir),
            "EVAL_TASK_DIR": str(task.root),
            "EVAL_OUTPUT_DIR": str(output_dir),
            "EVALKIT_DATASET": dataset,
        }
        if seed is not None:
            env["EVALKIT_SEED"] = str(seed)
        env.update({str(key): str(value) for key, value in (raw_command.get("env") or {}).items()})

        result = run_process(
            command,
            cwd=cwd,
            env=env,
            timeout=timeout,
            shell=shell,
        )
        stdout_path = logs_dir / f"verifier-{name}.stdout.log"
        stderr_path = logs_dir / f"verifier-{name}.stderr.log"
        stdout_path.write_text(result.get("stdout", ""), encoding="utf-8")
        stderr_path.write_text(result.get("stderr", ""), encoding="utf-8")

        entry = {
            "name": name,
            "command": result.get("command"),
            "exit_code": result.get("exit_code"),
            "timed_out": bool(result.get("timed_out")),
            "elapsed_seconds": result.get("elapsed_seconds"),
            "stdout_path": str(stdout_path),
            "stderr_path": str(stderr_path),
        }
        merged["commands"].append(entry)

        if result.get("timed_out"):
            merged["errors"].append(f"{name}: verifier timed out")
            continue
        if result.get("start_error"):
            merged["errors"].append(f"{name}: {result['start_error']}")
            continue

        result_data: Any = None
        result_file = raw_command.get("result_file")
        if result_file:
            resolved = Path(expand_placeholders(str(result_file), context))
            if not resolved.is_absolute():
                resolved = cwd / resolved
            if resolved.is_file():
                try:
                    result_data = _read_result_file(resolved)
                except json.JSONDecodeError as exc:
                    merged["errors"].append(f"{name}: result file is not valid JSON: {exc}")
            else:
                merged["errors"].append(f"{name}: result file not found: {resolved}")

        if result_data is None and result.get("stdout"):
            try:
                result_data = _parse_stdout(result.get("stdout", ""))
            except (json.JSONDecodeError, ValueError) as exc:
                merged["errors"].append(f"{name}: stdout is not valid JSON: {exc}")

        if result_data is None:
            if not result_file:
                merged["errors"].append(f"{name}: no result file and no JSON on stdout")
            continue

        _merge_result(merged, seen_checks, result_data, name, merged["errors"])

    merged["verification_error"] = bool(merged["errors"])
    return merged
