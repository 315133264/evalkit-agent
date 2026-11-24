from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "runs", "reports"}
PRIVATE_INPUTS_ENV = "EVALKIT_PRIVATE_INPUTS_DIR"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, data: Any) -> None:
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_tree(root: Path, skip_dirs: set[str] | None = None) -> str:
    skip = SKIP_DIRS | (skip_dirs or set())
    digest = hashlib.sha256()
    files: list[Path] = []
    for path in root.rglob("*"):
        if any(part in skip or part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if path.is_file():
            files.append(path)
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def sanitize_id(value: str, limit: int = 96) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-")
    return (cleaned or "run")[:limit]


def expand_placeholders(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, str):
        rendered = value
        for key, replacement in context.items():
            rendered = rendered.replace("{" + key + "}", str(replacement))
        return rendered
    if isinstance(value, list):
        return [expand_placeholders(item, context) for item in value]
    if isinstance(value, dict):
        return {key: expand_placeholders(item, context) for key, item in value.items()}
    return value


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def run_process(
    args: list[str] | str,
    *,
    cwd: Path,
    env: dict[str, str | None] | None = None,
    timeout: float | None = None,
    input_text: str | None = None,
    shell: bool = False,
) -> dict[str, Any]:
    """Run a command, capture output, and kill the whole process group on timeout."""
    merged_env = os.environ.copy()
    merged_env["PYTHONUNBUFFERED"] = "1"
    for key, value in (env or {}).items():
        if value is None:
            merged_env.pop(key, None)
        else:
            merged_env[key] = str(value)
    merged_env.pop(PRIVATE_INPUTS_ENV, None)

    if isinstance(args, list):
        args = [str(part) for part in args]

    started = time.monotonic()
    command_display = args if isinstance(args, str) else " ".join(str(part) for part in args)
    try:
        process = subprocess.Popen(
            args,
            cwd=str(cwd),
            env=merged_env,
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=shell,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        return {
            "command": command_display,
            "exit_code": 127,
            "stdout": "",
            "stderr": str(exc),
            "elapsed_seconds": 0.0,
            "timed_out": False,
            "start_error": str(exc),
        }

    timed_out = False
    try:
        stdout, stderr = process.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        stdout, stderr = process.communicate()

    elapsed = time.monotonic() - started
    return {
        "command": command_display,
        "exit_code": process.returncode if process.returncode is not None else -1,
        "stdout": stdout or "",
        "stderr": stderr or "",
        "elapsed_seconds": round(elapsed, 3),
        "timed_out": timed_out,
    }


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def python_version() -> str:
    return sys.version.split()[0]


def host_environment() -> dict[str, Any]:
    return {
        "python": python_version(),
        "platform": sys.platform,
        "hostname": os.uname().nodename if hasattr(os, "uname") else None,
        "cwd": os.getcwd(),
    }
