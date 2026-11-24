from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evalkit.adapters import (
    _arana_command,
    _closed_book_paths,
    _parse_json_payload,
    _service_error_from_output,
    _write_arana_outputs,
    run_agent,
)
from evalkit.models import AgentConfig, TaskPack
from evalkit.util import PRIVATE_INPUTS_ENV, run_process


class AranaParseTests(unittest.TestCase):
    def test_plain_json(self) -> None:
        payload = {"reply": "OK", "files": []}
        self.assertEqual(_parse_json_payload(json.dumps(payload)), payload)

    def test_json_after_progress_lines(self) -> None:
        text = 'starting\n{"task_id": "t1", "status": "succeeded", "result": "OK"}\n'
        parsed = _parse_json_payload(text)
        self.assertIsInstance(parsed, dict)
        self.assertEqual(parsed["status"], "succeeded")

    def test_invalid_text_returns_none(self) -> None:
        self.assertIsNone(_parse_json_payload("not json"))


class AranaOutputTests(unittest.TestCase):
    def test_files_and_reply_are_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            result = json.dumps(
                {
                    "reply": "done",
                    "files": [
                        {"path": "hello.txt", "content": "hello eval\n"},
                        {"path": "src/app.ts", "content": "export const ok = true;\n"},
                    ],
                }
            )
            written = _write_arana_outputs(workspace, result)
            self.assertEqual((workspace / "hello.txt").read_text(encoding="utf-8"), "hello eval\n")
            self.assertTrue((workspace / "src" / "app.ts").is_file())
            self.assertTrue((workspace / "RESPONSE.md").is_file())
            self.assertEqual(len(written), 3)

    def test_base64_file_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            result = json.dumps(
                {"files": [{"path": "bin/data.bin", "content_base64": "aGVsbG8="}]}
            )
            _write_arana_outputs(workspace, result)
            self.assertEqual((workspace / "bin" / "data.bin").read_bytes(), b"hello")

    def test_plain_text_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            _write_arana_outputs(workspace, "OK")
            self.assertEqual((workspace / "RESPONSE.md").read_text(encoding="utf-8"), "OK")

    def test_local_mode_does_not_extract_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            result = json.dumps({"files": [{"path": "hello.txt", "content": "hello eval\n"}]})
            _write_arana_outputs(workspace, result, extract_files=False)
            self.assertFalse((workspace / "hello.txt").exists())
            self.assertEqual((workspace / "RESPONSE.md").read_text(encoding="utf-8"), result)


class ClosedBookPathTests(unittest.TestCase):
    def test_snapshot_store_is_hidden_and_its_location_is_not_inherited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = root / "private service" / "manifests" / "inputs"
            backups = root / "private service" / "backups"
            inputs.mkdir(parents=True)
            backups.mkdir()
            with (
                patch.dict(os.environ, {PRIVATE_INPUTS_ENV: str(inputs)}),
                patch.object(Path, "cwd", return_value=root),
                patch("evalkit.adapters.__file__", str(root / "evalkit" / "adapters.py")),
            ):
                self.assertEqual(set(_closed_book_paths({}, root / "run")), {inputs, backups})
                child = run_process(
                    [sys.executable, "-c", f"import os; print({PRIVATE_INPUTS_ENV!r} in os.environ)"],
                    cwd=root,
                )
                self.assertEqual(child["stdout"].strip(), "False", child["stderr"])

    def test_desktop_sandbox_launcher_receives_snapshot_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = root / "var" / "manifests" / "inputs"
            backups = root / "var" / "backups"
            inputs.mkdir(parents=True)
            backups.mkdir()
            workspace = root / "run" / "workspace"
            agent = AgentConfig(
                id="desktop",
                name="desktop",
                builtin="zcode-ui",
                zcode={"sandbox": {"enabled": True, "start_script": "start"}},
            )
            task = TaskPack(root, {"id": "example"}, "prompt", {}, [], "")
            for private_inputs in ("", str(inputs)):
                with (
                    self.subTest(private_inputs=private_inputs),
                    patch.dict(os.environ, {PRIVATE_INPUTS_ENV: private_inputs}),
                    patch.object(Path, "cwd", return_value=root),
                    patch("evalkit.adapters.__file__", str(root / "evalkit" / "adapters.py")),
                    patch("evalkit.adapters.run_process", return_value={"exit_code": 1}) as process,
                ):
                    self.assertEqual(set(_closed_book_paths({}, workspace.parent)), {inputs, backups})
                    run_agent(agent, task, workspace, workspace.parent, root / "logs")
                    self.assertEqual(
                        process.call_args.args[0],
                        ["start", str(workspace), "9225", "--tmpfs", str(inputs), "--tmpfs", str(backups)],
                    )

    def test_hides_runs_except_current(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs = root / "runs"
            current = runs / "group" / "current"
            sibling = runs / "group" / "old"
            other = runs / "other"
            for path in (current, sibling, other):
                path.mkdir(parents=True)
            tasks = root / "tasks"
            tasks.mkdir()
            paths = _closed_book_paths(
                {
                    "paths": [str(tasks), str(runs)],
                    "hide_run_siblings": str(runs),
                },
                current,
            )
            resolved = {path.resolve() for path in paths}
            self.assertIn(tasks.resolve(), resolved)
            self.assertIn(sibling.resolve(), resolved)
            self.assertIn(other.resolve(), resolved)
            self.assertNotIn(current.resolve(), resolved)
            self.assertNotIn(runs.resolve(), resolved)


class ServiceErrorTests(unittest.TestCase):
    def test_rate_limit_marker(self) -> None:
        message = _service_error_from_output("", "provider.rate_limit: 429 You've reached your 5-hour usage limit")
        self.assertIsNotNone(message)
        self.assertIn("provider.rate_limit", message or "")

    def test_quota_marker(self) -> None:
        self.assertIsNotNone(_service_error_from_output("体验套餐可用额度已用完，请切换", ""))

    def test_authorization_grant_marker(self) -> None:
        message = _service_error_from_output("", "error: failed to run prompt: The provided authorization grant is invalid")
        self.assertIsNotNone(message)
        self.assertIn("authorization grant is invalid", message or "")

    def test_normal_output(self) -> None:
        self.assertIsNone(_service_error_from_output("build ok\ntests passed", ""))


class AranaCommandTests(unittest.TestCase):
    def test_command_uses_prompt_file_and_json(self) -> None:
        agent = AgentConfig(
            id="grok-arana",
            name="Grok Bot",
            builtin="arana",
            arana={"command": ["/opt/example-bridge/bin/arana"], "tunnel": "auto"},
        )
        command = _arana_command(agent, Path("/tmp/PROMPT.md"), 300)
        self.assertEqual(command[0], "/opt/example-bridge/bin/arana")
        self.assertIn("send", command)
        self.assertIn("--json", command)
        self.assertEqual(command[command.index("--timeout") + 1], "300")
        self.assertEqual(command[command.index("-f") + 1], "/tmp/PROMPT.md")
        self.assertEqual(command[command.index("--tunnel") + 1], "auto")


if __name__ == "__main__":
    unittest.main()
