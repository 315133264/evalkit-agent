from __future__ import annotations

import base64
import json
import os
import shlex
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .models import AgentConfig, TaskPack
from .util import PRIVATE_INPUTS_ENV, ensure_dir, expand_placeholders, now_iso, read_json, run_process


class AgentConfigError(Exception):
    pass


PROMPT_MODES = ("arg", "stdin", "file", "none")


def load_agents(config_path: Path) -> dict[str, AgentConfig]:
    data = read_json(config_path)
    raw_agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(raw_agents, dict) or not raw_agents:
        raise AgentConfigError(f"agent config must contain a non-empty agents object: {config_path}")

    project_dir = Path(os.environ.get("EVALKIT_ROOT") or Path(__file__).resolve().parents[1]).resolve()
    paths = {"project_dir": project_dir, "user_home": Path.home()}
    agents: dict[str, AgentConfig] = {}
    for agent_id, raw in raw_agents.items():
        if not isinstance(raw, dict):
            raise AgentConfigError(f"agent {agent_id} must be an object")
        raw = expand_placeholders(raw, paths)
        builtin = raw.get("builtin")
        command = raw.get("command")
        if not builtin and not command:
            raise AgentConfigError(f"agent {agent_id} must define builtin or command")
        prompt_mode = raw.get("prompt_mode", "stdin")
        if prompt_mode not in PROMPT_MODES:
            raise AgentConfigError(f"agent {agent_id} prompt_mode must be one of {', '.join(PROMPT_MODES)}")
        isolation_raw = raw.get("isolation") if isinstance(raw.get("isolation"), dict) else {}
        isolation_mode = isolation_raw.get("mode")
        if isolation_mode and isolation_mode not in ("bwrap", "root-hide", "none"):
            raise AgentConfigError(f"agent {agent_id} isolation.mode must be bwrap, root-hide or none")
        agents[agent_id] = AgentConfig(
            id=agent_id,
            name=str(raw.get("name", agent_id)),
            builtin=str(builtin) if builtin else None,
            command=command,
            prompt_mode=str(prompt_mode),
            shell=bool(raw.get("shell", False)),
            env={str(key): str(value) for key, value in (raw.get("env") or {}).items()},
            timeout_grace_seconds=int(raw.get("timeout_grace_seconds", 30)),
            version_command=raw.get("version_command"),
            model=raw.get("model"),
            reasoning_effort=raw.get("reasoning_effort"),
            reasoning_hint=raw.get("reasoning_hint"),
            model_controllable=bool(
                raw.get("model_controllable", builtin in (None, "zcode-ui"))
            ),
            image_flag=raw.get("image_flag"),
            track=str(raw.get("track", "current_configuration")),
            isolation=raw.get("isolation") if isinstance(raw.get("isolation"), dict) else {},
            webhook=raw.get("webhook") if isinstance(raw.get("webhook"), dict) else {},
            arana=raw.get("arana") if isinstance(raw.get("arana"), dict) else {},
            zcode=raw.get("zcode") if isinstance(raw.get("zcode"), dict) else {},
            notes=str(raw.get("notes", "")),
        )
    return agents


def build_prompt(
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    run_id: str,
    *,
    workspace_display: str | None = None,
    run_dir_display: str | None = None,
) -> str:
    prompt = task.prompt
    replacements = {
        "{{workspace}}": workspace_display or str(workspace),
        "{{task_id}}": task.id,
        "{{time_limit}}": str(task.time_limit_seconds),
        "{{run_id}}": run_id,
    }
    for key, value in replacements.items():
        prompt = prompt.replace(key, value)
    return prompt


def _write_log(path: Path, text: str) -> None:
    ensure_dir(path.parent)
    path.write_text(text, encoding="utf-8")


def _command_has_placeholder(command: list[str] | str, placeholder: str) -> bool:
    if isinstance(command, str):
        return placeholder in command
    return any(placeholder in str(part) for part in command)


def _normalise_command(command: list[str] | str, shell: bool) -> list[str] | str:
    if isinstance(command, str) and not shell:
        return shlex.split(command)
    return command


def _env_or_value(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    if value.startswith("$"):
        return os.environ.get(value[1:], "")
    return value


SERVICE_ERROR_MARKERS = (
    "provider.rate_limit",
    "you've reached your 5-hour usage limit",
    "usage limit",
    "体验套餐可用额度已用完",
    "当前系统繁忙，请更换模型",
    "额度已用完，请切换",
    "auth.login_required",
    "requires login before",
    "not logged in",
    "authorization grant is invalid",
    "no credential configured",
    "invalid_grant",
)


def _service_error_from_output(stdout: str | None, stderr: str | None) -> str | None:
    text = f"{stderr or ''}\n{stdout or ''}".lower()
    for marker in SERVICE_ERROR_MARKERS:
        if marker.lower() in text:
            return f"agent service error: {marker}"
    return None


def _with_reasoning_hint(agent: AgentConfig, prompt: str) -> str:
    effort = (agent.reasoning_effort or "").lower()
    hint = (agent.reasoning_hint or "").strip()
    if effort in ("high", "max", "highest") and hint:
        return prompt.rstrip() + "\n\n" + hint + "\n"
    return prompt


def webhook_post(agent: AgentConfig, message: str, timeout: float | None = None) -> dict[str, Any]:
    config = agent.webhook or {}
    url = _env_or_value(config.get("url")) or _env_or_value(config.get("url_env") and "$" + str(config["url_env"]))
    key = _env_or_value(config.get("key")) or _env_or_value(config.get("key_env") and "$" + str(config["key_env"]))
    if not url:
        raise AgentConfigError("webhook url is not configured (url or url_env)")
    if not key:
        raise AgentConfigError("webhook key is not configured (key or key_env)")
    message_field = str(config.get("message_field", "message"))
    payload = json.dumps({message_field: message}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )
    effective_timeout = timeout if timeout is not None else float(config.get("timeout_seconds", 600))
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=effective_timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            return {
                "status": int(response.status),
                "body": body,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "url": url,
                "timed_out": False,
            }
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return {
            "status": int(exc.code),
            "body": body,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "url": url,
            "timed_out": False,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "status": 0,
            "body": "",
            "error": str(exc),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "url": url,
            "timed_out": "timed out" in str(exc).lower(),
        }


def _write_webhook_outputs(workspace: Path, body: str) -> list[str]:
    written: list[str] = []
    text = ""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        data = None

    if isinstance(data, dict):
        files = data.get("files")
        if isinstance(files, list):
            for item in files:
                if not isinstance(item, dict):
                    continue
                raw_path = str(item.get("path", "")).strip()
                rel = Path(raw_path)
                if not raw_path or rel.is_absolute() or ".." in rel.parts:
                    continue
                target = workspace / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(item.get("content_base64"), str):
                    try:
                        target.write_bytes(base64.b64decode(item["content_base64"]))
                    except Exception:  # noqa: BLE001
                        continue
                elif isinstance(item.get("content"), str):
                    target.write_text(item["content"], encoding="utf-8")
                else:
                    continue
                written.append(str(target))
        for field in ("reply", "message", "content", "text", "output", "result"):
            if isinstance(data.get(field), str) and data[field].strip():
                text = data[field]
                break
        if not text:
            text = json.dumps(data, ensure_ascii=False, indent=2)
    else:
        text = body

    response_path = workspace / "RESPONSE.md"
    response_path.write_text(text or body, encoding="utf-8")
    written.append(str(response_path))
    return written


def webhook_ping(agent: AgentConfig, message: str = "请回复 OK") -> dict[str, Any]:
    return webhook_post(agent, message)


ARANA_DEFAULT_COMMAND = "arana"

ARANA_LOCAL_CONTEXT = """

## 执行环境

你可以直接访问本机文件系统和命令行。评测工作区（项目根目录）是：

`{workspace}`

请在该目录内完成全部工作：直接读取、创建、修改文件，运行构建和测试。不要修改该目录之外的文件。完成后用简短文字总结即可，不需要把文件内容贴回来。
"""

ARANA_OUTPUT_CONTRACT = """

## 远程交付协议

你正在通过远程桥接执行任务，不能直接写入评测工作区。请在最终回复中只输出一个 JSON 对象，不要使用 Markdown 代码块，也不要在 JSON 前后添加解释：

{"reply": "文字答案", "files": [{"path": "相对路径", "content": "文本内容"}]}

- 纯文字任务使用 `reply`；需要交付文件时使用 `files`。
- 二进制文件使用 `content_base64`，不要使用 `content`。
- `path` 必须是相对于工作区根目录的相对路径，不能是绝对路径，不能包含 `..`。
- 两个字段都可以省略，但至少提供一个。
"""

ZCODE_LOCAL_CONTEXT = """

## 执行环境

你可以直接访问本机文件系统和命令行。评测工作区（项目根目录）是：

`{workspace}`

请在该目录内完成全部工作：直接读取、创建、修改文件，运行构建和测试。不要修改该目录之外的文件。完成后用简短文字总结即可。
"""


def _parse_json_payload(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    lines = text.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].lstrip().startswith("{"):
            candidate = "\n".join(lines[index:]).strip()
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue
    return None


def _write_arana_outputs(workspace: Path, result: Any, *, extract_files: bool = True) -> list[str]:
    if not extract_files:
        body = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2)
        response_path = workspace / "RESPONSE.md"
        response_path.write_text(body or "", encoding="utf-8")
        return [str(response_path)]
    data = result
    if isinstance(result, str):
        parsed = _parse_json_payload(result)
        if parsed is not None:
            data = parsed
    if isinstance(data, str):
        body = data
    elif data is None:
        body = ""
    else:
        body = json.dumps(data, ensure_ascii=False)
    return _write_webhook_outputs(workspace, body)


def _arana_command(agent: AgentConfig, prompt_path: Path, timeout_seconds: int) -> list[str]:
    config = agent.arana or {}
    configured = config.get("command") or ARANA_DEFAULT_COMMAND
    command = _normalise_command(configured, False)
    if not isinstance(command, list):
        command = [str(command)]
    command = [*command, "send", "--json", "--timeout", str(int(timeout_seconds)), "-f", str(prompt_path)]
    tunnel = config.get("tunnel")
    if tunnel:
        command.extend(["--tunnel", str(tunnel)])
    public_url = config.get("public_url")
    if public_url:
        command.extend(["--public-url", str(public_url)])
    return command


def _sudo(args: list[str]) -> dict[str, Any]:
    return run_process(["sudo", "-n", *args], cwd=Path.cwd(), timeout=30)


def _path_state(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "path": str(path),
        "uid": stat.st_uid,
        "gid": stat.st_gid,
        "mode": stat.st_mode & 0o7777,
    }


def _restore_paths(states: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    for state in reversed(states):
        path = str(state["path"])
        owner = f"{state['uid']}:{state['gid']}"
        mode = format(int(state["mode"]), "o")
        result = _sudo(["chown", owner, path])
        if result.get("exit_code") != 0:
            errors.append(f"chown {path}: {result.get('stderr', '').strip()}")
        result = _sudo(["chmod", mode, path])
        if result.get("exit_code") != 0:
            errors.append(f"chmod {path}: {result.get('stderr', '').strip()}")
    return errors


def _private_input_paths() -> list[Path]:
    # Direct evalkit runs can share a host with the default evald service.
    default_inputs = Path("var/manifests/inputs")
    stores = [Path(__file__).resolve().parents[1] / default_inputs]
    if (Path.cwd() / "configs/service.json").is_file():
        stores.append(Path.cwd() / default_inputs)
    if private_inputs := os.environ.get(PRIVATE_INPUTS_ENV):
        stores.append(Path(private_inputs))
    paths = []
    for inputs in stores:
        for path in (inputs, inputs.parent.parent / "backups"):
            if path.is_dir() and path not in paths:
                paths.append(path)
    return paths


def _closed_book_paths(config: dict[str, Any], run_dir: Path) -> list[Path]:
    paths: list[Path] = _private_input_paths()
    for raw in config.get("paths") or []:
        path = Path(str(raw)).expanduser()
        if path.exists():
            paths.append(path)
    hide_runs = config.get("hide_run_siblings")
    if hide_runs:
        resolved_run = run_dir.resolve()
        if isinstance(hide_runs, str):
            roots = [Path(hide_runs).expanduser()]
        else:
            roots = [run_dir.parent]
        for root in roots:
            if not root.is_dir():
                continue
            for child in root.iterdir():
                resolved_child = child.resolve()
                if resolved_run == resolved_child or resolved_run.is_relative_to(resolved_child):
                    # The current run lives under this child; hide only its siblings.
                    if resolved_child.is_dir():
                        for sub in resolved_child.iterdir():
                            if sub.resolve() != resolved_run:
                                paths.append(sub)
                else:
                    paths.append(child)
    unique: list[Path] = []
    resolved_run = run_dir.resolve()
    for path in paths:
        resolved = path.resolve()
        if resolved == resolved_run or resolved_run.is_relative_to(resolved):
            # Never hide the current workspace or one of its ancestors.
            continue
        if resolved not in unique:
            unique.append(resolved)
    return unique


def _hide_closed_book(config: dict[str, Any], run_dir: Path, logs_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    paths = _closed_book_paths(config, run_dir)
    states = [_path_state(path) for path in paths]
    state_path = logs_dir / "closed-book.json"
    state_path.write_text(
        json.dumps({"run_dir": str(run_dir), "states": states, "applied": False}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    applied: list[dict[str, Any]] = []
    try:
        for state in states:
            path = str(state["path"])
            result = _sudo(["chown", "root:root", path])
            if result.get("exit_code") != 0:
                raise RuntimeError(f"closed-book chown failed for {path}: {result.get('stderr', '').strip()}")
            result = _sudo(["chmod", "700", path])
            if result.get("exit_code") != 0:
                raise RuntimeError(f"closed-book chmod failed for {path}: {result.get('stderr', '').strip()}")
            applied.append(state)
    except Exception:
        _restore_paths(applied)
        raise
    state_path.write_text(
        json.dumps({"run_dir": str(run_dir), "states": states, "applied": True}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return states, [str(path) for path in paths]


def restore_closed_book(state_file: Path) -> list[str]:
    data = read_json(state_file)
    if not isinstance(data, dict):
        raise AgentConfigError(f"invalid closed-book state file: {state_file}")
    errors = _restore_paths(list(data.get("states") or []))
    if not errors:
        data["applied"] = False
        data["restored"] = True
        state_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return errors


def _run_arana(
    agent: AgentConfig,
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    logs_dir: Path,
    prompt: str,
    prompt_path: Path,
    send_timeout: int,
) -> dict[str, Any]:
    config = agent.arana or {}
    prompt_path = prompt_path.resolve()
    prompt = _with_reasoning_hint(agent, prompt)
    access = str(config.get("workspace_access", "local")).lower()
    if access == "local":
        prompt_path.write_text(prompt + ARANA_LOCAL_CONTEXT.format(workspace=workspace), encoding="utf-8")
    elif bool(config.get("append_contract", True)):
        prompt_path.write_text(prompt + ARANA_OUTPUT_CONTRACT, encoding="utf-8")
    else:
        prompt_path.write_text(prompt, encoding="utf-8")
    command = _arana_command(agent, prompt_path, send_timeout)
    started_at = now_iso()

    closed_book = config.get("closed_book") or {}
    if isinstance(closed_book, bool):
        closed_book = {"enabled": closed_book}
    hidden_states: list[dict[str, Any]] = []
    hidden_paths: list[str] = []
    hide_error: str | None = None
    if closed_book.get("enabled", False):
        try:
            hidden_states, hidden_paths = _hide_closed_book(closed_book, run_dir, logs_dir)
        except Exception as exc:  # noqa: BLE001
            hide_error = f"closed-book isolation failed: {exc}"

    restore_errors: list[str] = []
    if hide_error:
        result: dict[str, Any] = {
            "command": command,
            "exit_code": 1,
            "stdout": "",
            "stderr": hide_error + "\n",
            "elapsed_seconds": 0.0,
            "timed_out": False,
            "start_error": hide_error,
        }
    else:
        try:
            result = run_process(
                command,
                cwd=workspace,
                env=agent.env,
                timeout=send_timeout + 180,
                shell=False,
            )
        finally:
            if hidden_states:
                restore_errors = _restore_paths(hidden_states)
                if restore_errors:
                    (logs_dir / "closed-book-restore-errors.txt").write_text(
                        "\n".join(restore_errors) + "\n", encoding="utf-8"
                    )

    stdout_path = logs_dir / "agent.stdout.log"
    stderr_path = logs_dir / "agent.stderr.log"
    _write_log(stdout_path, result.get("stdout", ""))
    _write_log(stderr_path, result.get("stderr", ""))

    job = _parse_json_payload(result.get("stdout", ""))
    arana_status = None
    written: list[str] = []
    if isinstance(job, dict):
        arana_status = job.get("status")
        written = _write_arana_outputs(workspace, job.get("result"), extract_files=(access != "local"))
        job_path = logs_dir / "arana-job.json"
        job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        job_path = None
        written = _write_arana_outputs(workspace, result.get("stdout", ""), extract_files=(access != "local"))

    exit_code = result.get("exit_code")
    if result.get("timed_out"):
        exit_code = 3
    start_error = result.get("start_error")
    if start_error is None and job is None and exit_code not in (0, 2, 3):
        start_error = "arana did not return a JSON job object"

    return {
        "builtin": "arana",
        "command": result.get("command"),
        "exit_code": exit_code,
        "timed_out": bool(result.get("timed_out")),
        "elapsed_seconds": result.get("elapsed_seconds"),
        "started_at": started_at,
        "stopped_at": now_iso(),
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "prompt_path": str(prompt_path),
        "arana_task_id": (job or {}).get("task_id") if isinstance(job, dict) else None,
        "arana_status": arana_status,
        "arana_job_path": str(job_path) if job_path else None,
        "webhook_files": written,
        "closed_book": {
            "enabled": bool(closed_book.get("enabled", False)),
            "paths": hidden_paths,
            "hide_error": hide_error,
            "restore_errors": restore_errors,
        },
        "start_error": start_error,
    }


def _run_zcode_ui(
    agent: AgentConfig,
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    logs_dir: Path,
    prompt: str,
    prompt_path: Path,
    send_timeout: int,
) -> dict[str, Any]:
    config = agent.zcode or {}
    prompt_path = prompt_path.resolve()
    stdout_path = logs_dir / "agent.stdout.log"
    stderr_path = logs_dir / "agent.stderr.log"
    started_at = now_iso()
    sandbox = config.get("sandbox") or {}

    sandbox_root: str | None = None
    sandbox_start_output = ""
    if sandbox.get("enabled"):
        start_script = str(sandbox.get("start_script") or Path(__file__).resolve().parents[1] / "scripts/zcode-sandbox-start.sh")
        stop_script = str(sandbox.get("stop_script") or Path(__file__).resolve().parents[1] / "scripts/zcode-sandbox-stop.sh")
        port = int(sandbox.get("port", 9225))
        # A stale sandbox from a crashed run must not occupy the port.
        run_process([stop_script], cwd=Path.cwd(), timeout=30, shell=False)
        start_command = [start_script, str(workspace), str(port)]
        for path in _private_input_paths():
            start_command.extend(["--tmpfs", str(path)])
        start_result = run_process(
            start_command,
            cwd=Path.cwd(),
            timeout=60,
            shell=False,
        )
        sandbox_start_output = (start_result.get("stdout") or "") + (start_result.get("stderr") or "")
        if start_result.get("exit_code") != 0:
            message = f"ZCode sandbox failed to start: {sandbox_start_output.strip()[-1000:]}"
            _write_log(stdout_path, start_result.get("stdout", ""))
            _write_log(stderr_path, start_result.get("stderr", ""))
            return {
                "builtin": "zcode-ui",
                "command": ["__zcode_ui__", "sandbox"],
                "exit_code": 1,
                "timed_out": False,
                "elapsed_seconds": 0.0,
                "started_at": started_at,
                "stopped_at": now_iso(),
                "stdout_path": str(stdout_path),
                "stderr_path": str(stderr_path),
                "prompt_path": str(prompt_path),
                "zcode_result_path": None,
                "closed_book": {"enabled": False, "paths": [], "hide_error": None, "restore_errors": []},
                "sandbox": {"enabled": True, "root": None, "start_error": message},
                "start_error": message,
            }
        lines = [line.strip() for line in (start_result.get("stdout") or "").splitlines() if line.strip()]
        sandbox_root = lines[-1] if lines else None
        cdp_url = f"http://127.0.0.1:{port}"
        execution_workspace = Path(str(sandbox.get("workspace_path") or Path.home() / ".zcode-eval-work"))
    else:
        cdp_url = str(config.get("cdp_url", "http://127.0.0.1:9222")).rstrip("/")
        execution_workspace = workspace

    prompt_path.write_text(
        prompt + ZCODE_LOCAL_CONTEXT.format(workspace=execution_workspace),
        encoding="utf-8",
    )
    script = str(config.get("script") or Path(__file__).resolve().parents[1] / "scripts/zcode-ui-send.cjs")
    result_path = logs_dir / "zcode-result.json"

    try:
        with urllib.request.urlopen(cdp_url + "/json/version", timeout=3) as response:
            cdp_version = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        if sandbox_root:
            run_process([str(sandbox.get("stop_script") or Path(__file__).resolve().parents[1] / "scripts/zcode-sandbox-stop.sh"), sandbox_root], cwd=Path.cwd(), timeout=30, shell=False)
        message = f"ZCode CDP endpoint is not reachable at {cdp_url}: {exc}"
        _write_log(stdout_path, "")
        _write_log(stderr_path, message + "\n")
        return {
            "builtin": "zcode-ui",
            "command": ["__zcode_ui__", cdp_url],
            "exit_code": 1,
            "timed_out": False,
            "elapsed_seconds": 0.0,
            "started_at": started_at,
            "stopped_at": now_iso(),
            "stdout_path": str(stdout_path),
            "stderr_path": str(stderr_path),
            "prompt_path": str(prompt_path),
            "zcode_result_path": None,
            "closed_book": {"enabled": False, "paths": [], "hide_error": None, "restore_errors": []},
            "sandbox": {"enabled": bool(sandbox.get("enabled")), "root": sandbox_root},
            "start_error": message,
        }

    closed_book = config.get("closed_book") or {}
    if isinstance(closed_book, bool):
        closed_book = {"enabled": closed_book}
    hidden_states: list[dict[str, Any]] = []
    hidden_paths: list[str] = []
    hide_error: str | None = None
    # The bwrap sandbox already hides task bank/old runs. Only use root-hide
    # when the sandbox launcher is not active.
    if closed_book.get("enabled", False) and not sandbox.get("enabled"):
        try:
            hidden_states, hidden_paths = _hide_closed_book(closed_book, run_dir, logs_dir)
        except Exception as exc:  # noqa: BLE001
            hide_error = f"closed-book isolation failed: {exc}"

    restore_errors: list[str] = []
    if hide_error:
        result: dict[str, Any] = {
            "command": ["__zcode_ui__", cdp_url],
            "exit_code": 1,
            "stdout": "",
            "stderr": hide_error + "\n",
            "elapsed_seconds": 0.0,
            "timed_out": False,
            "start_error": hide_error,
        }
    else:
        command = [
            "node",
            script,
            "--cdp",
            cdp_url,
            "--prompt-file",
            str(prompt_path),
            "--result-file",
            str(result_path),
            "--timeout",
            str(int(send_timeout)),
            "--model",
            str(agent.model or config.get("model") or "GLM-5.3-Flash"),
            "--effort",
            str(config.get("reasoning_effort") or agent.reasoning_effort or "max"),
        ]
        env = dict(agent.env)
        if config.get("node_path"):
            env["NODE_PATH"] = str(config["node_path"])
        try:
            result = run_process(
                command,
                cwd=workspace,
                env=env,
                timeout=send_timeout + 180,
                shell=False,
            )
        finally:
            if hidden_states:
                restore_errors = _restore_paths(hidden_states)
                if restore_errors:
                    (logs_dir / "closed-book-restore-errors.txt").write_text(
                        "\n".join(restore_errors) + "\n", encoding="utf-8"
                    )
            if sandbox_root:
                stop_result = run_process(
                    [str(sandbox.get("stop_script") or Path(__file__).resolve().parents[1] / "scripts/zcode-sandbox-stop.sh"), sandbox_root],
                    cwd=Path.cwd(),
                    timeout=30,
                    shell=False,
                )
                if stop_result.get("exit_code") not in (0, None):
                    (logs_dir / "zcode-sandbox-stop-errors.txt").write_text(
                        (stop_result.get("stderr") or "") + "\n", encoding="utf-8"
                    )

    _write_log(stdout_path, result.get("stdout", ""))
    _write_log(stderr_path, result.get("stderr", ""))

    data: dict[str, Any] = {}
    if result_path.is_file():
        try:
            data = json.loads(result_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    text = str(data.get("text") or "")
    (workspace / "RESPONSE.md").write_text(text, encoding="utf-8")

    exit_code = result.get("exit_code")
    timed_out = bool(result.get("timed_out") or data.get("timed_out"))
    if timed_out:
        exit_code = 3
    start_error = result.get("start_error") or data.get("error")
    if data and not data.get("ok") and not start_error and not timed_out:
        start_error = "ZCode UI automation did not complete"

    return {
        "builtin": "zcode-ui",
        "command": result.get("command"),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "elapsed_seconds": result.get("elapsed_seconds"),
        "started_at": started_at,
        "stopped_at": now_iso(),
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "prompt_path": str(prompt_path),
        "zcode_result_path": str(result_path) if result_path.is_file() else None,
        "zcode_cdp_version": cdp_version.get("Browser") if isinstance(cdp_version, dict) else None,
        "sandbox": {
            "enabled": bool(sandbox.get("enabled")),
            "root": sandbox_root,
            "start_output": sandbox_start_output[-1000:] if sandbox_start_output else "",
            "workspace": str(execution_workspace),
        },
        "closed_book": {
            "enabled": bool(closed_book.get("enabled", False)) and not sandbox.get("enabled"),
            "paths": hidden_paths,
            "hide_error": hide_error,
            "restore_errors": restore_errors,
        },
        "start_error": start_error,
    }


def _run_webhook(
    agent: AgentConfig,
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    logs_dir: Path,
    prompt: str,
    prompt_path: Path,
) -> dict[str, Any]:
    result = webhook_post(agent, prompt)
    response_path = logs_dir / "webhook-response.json"
    response_path.write_text(
        json.dumps(
            {
                "status": result.get("status"),
                "elapsed_seconds": result.get("elapsed_seconds"),
                "error": result.get("error"),
                "body": result.get("body", ""),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    written = _write_webhook_outputs(workspace, result.get("body", ""))
    log_path = logs_dir / "agent.log"
    log_path.write_text(
        f"webhook status={result.get('status')} elapsed={result.get('elapsed_seconds')}s\n"
        f"files={written}\n",
        encoding="utf-8",
    )
    ok = 200 <= int(result.get("status") or 0) < 300
    return {
        "builtin": "webhook",
        "command": ["__webhook__", str(result.get("url"))],
        "exit_code": 0 if ok else 1,
        "timed_out": bool(result.get("timed_out")),
        "elapsed_seconds": result.get("elapsed_seconds"),
        "started_at": now_iso(),
        "stopped_at": now_iso(),
        "stdout_path": str(response_path),
        "stderr_path": None,
        "prompt_path": str(prompt_path),
        "webhook_status": result.get("status"),
        "webhook_response_path": str(response_path),
        "webhook_files": written,
        "start_error": result.get("error"),
    }


def _bwrap_command(
    agent: AgentConfig,
    command: list[str] | str,
    workspace: Path,
    run_dir: Path,
    seed: int | None = None,
    dataset: str | None = None,
) -> list[str]:
    if not isinstance(command, list):
        raise AgentConfigError("bwrap isolation requires a list command, not a shell string")
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise AgentConfigError("bwrap isolation requested but bwrap is not installed")

    args: list[str] = [
        bwrap,
        "--die-with-parent",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--unshare-cgroup",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/sbin",
        "/sbin",
        "--ro-bind",
        "/etc",
        "/etc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home",
        "--dir",
        "/home/agent",
    ]
    created: set[str] = {"/home", "/home/agent"}

    def add_parents(path: Path) -> None:
        parts = path.parts
        for index in range(1, len(parts)):
            parent = str(Path(*parts[: index + 1]))
            if parent not in created:
                args.extend(["--dir", parent])
                created.add(parent)

    for raw in agent.isolation.get("read_paths", []):
        path = Path(str(raw))
        if path.exists():
            add_parents(path.parent)
            args.extend(["--ro-bind", str(path), str(path)])

    for raw in agent.isolation.get("write_paths", []):
        path = Path(str(raw))
        if path.exists():
            add_parents(path.parent)
            args.extend(["--bind", str(path), str(path)])

    args.extend(
        [
            "--dir",
            "/work",
            "--bind",
            str(run_dir),
            "/work",
            "--chdir",
            "/work/workspace",
            "--setenv",
            "HOME",
            "/home/agent",
            "--setenv",
            "PATH",
            os.environ.get("PATH", "/usr/bin:/bin"),
            "--setenv",
            "TMPDIR",
            "/tmp",
        ]
    )
    if agent.isolation.get("codex_home"):
        # Keep login material and client state outside the host run directory.
        codex_home = "/home/agent/.codex"
        args.extend(["--tmpfs", codex_home, "--setenv", "CODEX_HOME", codex_home])
        auth_source = agent.isolation.get("codex_auth")
        if auth_source and Path(auth_source).is_file():
            args.extend(["--ro-bind", str(Path(auth_source).resolve()), f"{codex_home}/auth.json"])
    if agent.model:
        args.extend(["--setenv", "AGENT_MODEL", agent.model])
    if agent.reasoning_effort:
        args.extend(["--setenv", "AGENT_REASONING_EFFORT", agent.reasoning_effort])
    if seed is not None:
        args.extend(["--setenv", "EVALKIT_SEED", str(seed)])
    if dataset is not None:
        args.extend(["--setenv", "EVALKIT_DATASET", str(dataset)])
    for key, value in (agent.isolation.get("env") or {}).items():
        args.extend(["--setenv", str(key), str(value)])

    args.append("--")
    args.extend(command)
    return args


def run_agent(
    agent: AgentConfig,
    task: TaskPack,
    workspace: Path,
    run_dir: Path,
    logs_dir: Path,
    *,
    timeout_override: float | None = None,
    seed: int | None = None,
    dataset: str | None = None,
) -> dict[str, Any]:
    ensure_dir(logs_dir)
    ensure_dir(workspace)
    sandboxed = agent.isolation.get("mode") == "bwrap"
    workspace_display = "/work/workspace" if sandboxed else str(workspace)
    run_dir_display = "/work" if sandboxed else str(run_dir)
    prompt = build_prompt(
        task,
        workspace,
        run_dir,
        run_dir.name,
        workspace_display=workspace_display,
        run_dir_display=run_dir_display,
    )
    prompt_path = workspace / "PROMPT.md"
    prompt_path.write_text(prompt, encoding="utf-8")

    started_at = now_iso()
    if agent.builtin == "dryrun":
        solution = task.root / f"solution-{dataset}" if dataset else task.root / "solution"
        if not solution.is_dir():
            solution = task.root / "solution"
        if solution.is_dir():
            import shutil

            shutil.copytree(solution, workspace, dirs_exist_ok=True)
            message = f"dryrun: copied solution from {solution}\n"
        else:
            message = "dryrun: no solution directory; workspace left as fixtures\n"
        log_path = logs_dir / "agent.log"
        _write_log(log_path, message)
        return {
            "builtin": "dryrun",
            "command": ["__dryrun__"],
            "exit_code": 0,
            "timed_out": False,
            "elapsed_seconds": 0.0,
            "started_at": started_at,
            "stopped_at": now_iso(),
            "stdout_path": str(log_path),
            "stderr_path": None,
            "prompt_path": str(prompt_path),
        }

    if agent.builtin == "manual":
        manual_path = workspace / "MANUAL_RUN.md"
        manual_path.write_text(
            "# Manual agent run\n\n"
            "Use the product's normal interface (web, desktop, cloud computer) with the prompt below.\n"
            "Save all deliverables into this workspace, then run:\n\n"
            f"```bash\npython3 -m evalkit verify --run {run_dir}\n```\n\n"
            "## Prompt\n\n"
            f"{prompt}\n",
            encoding="utf-8",
        )
        log_path = logs_dir / "agent.log"
        _write_log(log_path, f"manual run pending: {manual_path}\n")
        return {
            "builtin": "manual",
            "manual": True,
            "command": ["__manual__"],
            "exit_code": 0,
            "timed_out": False,
            "elapsed_seconds": 0.0,
            "started_at": started_at,
            "stopped_at": now_iso(),
            "stdout_path": str(log_path),
            "stderr_path": None,
            "prompt_path": str(prompt_path),
        }

    if agent.builtin == "webhook":
        return _run_webhook(agent, task, workspace, run_dir, logs_dir, prompt, prompt_path)

    if agent.builtin == "arana":
        send_timeout = int(timeout_override) if timeout_override else task.time_limit_seconds + max(0, agent.timeout_grace_seconds)
        if send_timeout <= 0:
            send_timeout = 600
        return _run_arana(agent, task, workspace, run_dir, logs_dir, prompt, prompt_path, send_timeout)

    if agent.builtin == "zcode-ui":
        send_timeout = int(timeout_override) if timeout_override else task.time_limit_seconds + max(0, agent.timeout_grace_seconds)
        if send_timeout <= 0:
            send_timeout = 600
        return _run_zcode_ui(agent, task, workspace, run_dir, logs_dir, prompt, prompt_path, send_timeout)

    if not agent.command:
        raise AgentConfigError(f"agent {agent.id} has no command")

    context = {
        "prompt": prompt,
        "prompt_file": f"{workspace_display}/PROMPT.md" if sandboxed else str(prompt_path),
        "workspace": workspace_display,
        "run_dir": run_dir_display,
        "task_id": task.id,
        "run_id": run_dir.name,
        "output": f"{run_dir_display}/output" if sandboxed else str(run_dir / "output"),
    }

    command = expand_placeholders(agent.command, context)
    if agent.prompt_mode == "file" and not _command_has_placeholder(agent.command, "{prompt_file}"):
        if isinstance(command, list):
            command = [*command, context["prompt_file"]]
    if agent.prompt_mode == "arg" and not _command_has_placeholder(agent.command, "{prompt}"):
        if isinstance(command, list):
            command = [*command, prompt]
    command = _normalise_command(command, agent.shell)
    images = ((task.spec.get("agent_inputs") or {}).get("images") or []) if isinstance(task.spec.get("agent_inputs"), dict) else []
    if agent.image_flag and isinstance(command, list):
        image_args: list[str] = []
        for image in images:
            image_args.extend([str(agent.image_flag), f"{context['workspace']}/{image}"])
        if image_args:
            if command and command[-1] == "-":
                command = [*command[:-1], *image_args, "-"]
            else:
                command = [*command, *image_args]
    if sandboxed:
        command = _bwrap_command(agent, command, workspace, run_dir, seed=seed, dataset=dataset)

    timeout = timeout_override
    if timeout is None and task.time_limit_seconds > 0:
        timeout = task.time_limit_seconds + max(0, agent.timeout_grace_seconds)

    input_text = prompt if agent.prompt_mode == "stdin" else None
    run_env = dict(agent.env)
    if agent.model:
        run_env["AGENT_MODEL"] = agent.model
    if agent.reasoning_effort:
        run_env["AGENT_REASONING_EFFORT"] = agent.reasoning_effort
    if seed is not None:
        run_env["EVALKIT_SEED"] = str(seed)
    if dataset is not None:
        run_env["EVALKIT_DATASET"] = str(dataset)

    closed_book = agent.isolation.get("closed_book") or {}
    if isinstance(closed_book, bool):
        closed_book = {"enabled": closed_book}
    hidden_states: list[dict[str, Any]] = []
    hidden_paths: list[str] = []
    hide_error: str | None = None
    restore_errors: list[str] = []
    if agent.isolation.get("mode") == "root-hide" and closed_book.get("enabled", False):
        try:
            hidden_states, hidden_paths = _hide_closed_book(closed_book, run_dir, logs_dir)
        except Exception as exc:  # noqa: BLE001
            hide_error = f"closed-book isolation failed: {exc}"

    if hide_error:
        result = {
            "command": command,
            "exit_code": 1,
            "stdout": "",
            "stderr": hide_error + "\n",
            "elapsed_seconds": 0.0,
            "timed_out": False,
            "start_error": hide_error,
        }
    else:
        try:
            result = run_process(
                command,
                cwd=workspace,
                env=run_env,
                timeout=timeout,
                input_text=input_text,
                shell=agent.shell,
            )
        finally:
            if hidden_states:
                restore_errors = _restore_paths(hidden_states)
                if restore_errors:
                    (logs_dir / "closed-book-restore-errors.txt").write_text(
                        "\n".join(restore_errors) + "\n", encoding="utf-8"
                    )

    stdout_path = logs_dir / "agent.stdout.log"
    stderr_path = logs_dir / "agent.stderr.log"
    _write_log(stdout_path, result.get("stdout", ""))
    _write_log(stderr_path, result.get("stderr", ""))

    return {
        "builtin": None,
        "command": result.get("command"),
        "exit_code": result.get("exit_code"),
        "timed_out": bool(result.get("timed_out")),
        "elapsed_seconds": result.get("elapsed_seconds"),
        "started_at": started_at,
        "stopped_at": now_iso(),
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "prompt_path": str(prompt_path),
        "closed_book": {
            "enabled": bool(closed_book.get("enabled", False)) and agent.isolation.get("mode") == "root-hide",
            "paths": hidden_paths,
            "hide_error": hide_error,
            "restore_errors": restore_errors,
        },
        "start_error": result.get("start_error")
        or _service_error_from_output(result.get("stdout"), result.get("stderr")),
    }


def capture_version(agent: AgentConfig) -> dict[str, Any]:
    if not agent.version_command:
        return {"command": None, "stdout": "", "stderr": "", "exit_code": None}
    command = _normalise_command(agent.version_command, agent.shell)
    result = run_process(command, cwd=Path.cwd(), env=agent.env, timeout=30, shell=agent.shell)
    return {
        "command": result.get("command"),
        "stdout": (result.get("stdout") or "").strip(),
        "stderr": (result.get("stderr") or "").strip(),
        "exit_code": result.get("exit_code"),
    }
