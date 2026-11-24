from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from evalkit.adapters import _bwrap_command
from evalkit.runner import RunOptions, prune_run_artifacts, resolve_task_agent, run_suite, run_task, verify_run
from evalkit.models import AgentConfig

ROOT = Path(__file__).resolve().parents[1]


class RunnerTests(unittest.TestCase):
    def test_dryrun_produces_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "runs"
            record = run_task(
                RunOptions(
                    task_path=ROOT / "tasks" / "examples" / "dev-smoke",
                    agent_id="dryrun",
                    config_path=ROOT / "configs" / "agents.example.json",
                    out_dir=out,
                )
            )
            self.assertEqual(record["outcome"], "passed")
            self.assertEqual(record["task_score"], 100.0)
            self.assertTrue(record["task_pass"])
            run_dir = out / record["run_id"]
            self.assertTrue((run_dir / "run-record.json").is_file())
            self.assertTrue((run_dir / "verification.json").is_file())
            self.assertIsNotNone(record["workspace_hash_before"])
            self.assertIsNotNone(record["workspace_hash_after"])

    def test_prune_run_artifacts_removes_codex_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "workspace"
            (workspace / "node_modules" / "pkg").mkdir(parents=True)
            (workspace / "dist").mkdir()
            (workspace / "src").mkdir()
            (workspace / "src" / "keep.txt").write_text("keep", encoding="utf-8")
            codex_home = root / "codex-home"
            (codex_home / "cache" / "remote").mkdir(parents=True)
            (codex_home / "cache" / "remote" / "catalog.json").write_text("x", encoding="utf-8")
            (codex_home / "plugins" / "cache").mkdir(parents=True)
            (codex_home / "auth.json").write_text("{}", encoding="utf-8")
            (codex_home / "history.jsonl").write_text("{}\n", encoding="utf-8")

            prune_run_artifacts(root, workspace)

            self.assertFalse((workspace / "node_modules").exists())
            self.assertFalse((workspace / "dist").exists())
            self.assertFalse((codex_home / "cache").exists())
            self.assertFalse((codex_home / "plugins").exists())
            self.assertFalse((codex_home / "history.jsonl").exists())
            self.assertTrue((workspace / "src" / "keep.txt").is_file())
            self.assertFalse((codex_home / "auth.json").exists())

    @unittest.skipUnless(shutil.which("bwrap"), "requires bubblewrap")
    def test_codex_login_is_only_mounted_in_the_ephemeral_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "fixture-auth.json"
            auth.write_text("{}", encoding="utf-8")
            run = root / "run"
            workspace = run / "workspace"
            workspace.mkdir(parents=True)
            agent = AgentConfig(id="codex", name="Codex", isolation={"codex_home": True, "codex_auth": str(auth)})
            command = _bwrap_command(agent, ["true"], workspace, run)
            mount = command.index(str(auth))
            self.assertEqual(command[mount-1:mount+2], ["--ro-bind", str(auth), "/home/agent/.codex/auth.json"])
            self.assertFalse((run / "codex-home").exists())

    def test_relative_out_dir_is_resolved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            previous = Path.cwd()
            os.chdir(tmp)
            try:
                record = run_task(
                    RunOptions(
                        task_path=ROOT / "tasks" / "examples" / "dev-smoke",
                        agent_id="dryrun",
                        config_path=ROOT / "configs" / "agents.example.json",
                        out_dir=Path("runs"),
                    )
                )
            finally:
                os.chdir(previous)
            self.assertEqual(record["outcome"], "passed")
            workspace = Path(record["artifacts"]["workspace"])
            self.assertTrue(workspace.is_absolute())
            self.assertTrue((workspace / "hello.txt").is_file())

    def test_run_suite_honors_task_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = root / "task"
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", task_dir)
            spec = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
            spec["repeats"] = 2
            (task_dir / "task.json").write_text(json.dumps(spec), encoding="utf-8")
            suite = root / "suite.json"
            suite.write_text(json.dumps({"tasks": ["dev-smoke"], "repeats": None}), encoding="utf-8")
            records = run_suite(
                suite,
                task_dir.parent,
                "dryrun",
                ROOT / "configs" / "agents.example.json",
                root / "runs",
            )
            self.assertEqual(len(records), 2)
            self.assertEqual({record["repeat_index"] for record in records}, {1, 2})

    def test_task_model_override_is_applied(self) -> None:
        from types import SimpleNamespace

        agent = AgentConfig(id="zcode", name="ZCode", model="GLM-5.3-Flash", model_controllable=True)
        task = SimpleNamespace(models={"zcode": "GLM-5.3"}, reasoning_effort_overrides={})
        effective, info = resolve_task_agent(agent, task)
        self.assertEqual(effective.model, "GLM-5.3")
        self.assertTrue(info["applied"])
        self.assertEqual(info["requested_model"], "GLM-5.3")

    def test_task_model_override_is_ignored_for_uncontrollable_agent(self) -> None:
        from types import SimpleNamespace

        agent = AgentConfig(id="grok", name="Grok", model=None, model_controllable=False)
        task = SimpleNamespace(models={"grok": "grok-4.6"}, reasoning_effort_overrides={})
        effective, info = resolve_task_agent(agent, task)
        self.assertIsNone(effective.model)
        self.assertFalse(info["applied"])
        self.assertIn("does not expose", info["ignored_reason"])

    def test_task_effort_override_is_applied(self) -> None:
        from types import SimpleNamespace

        agent = AgentConfig(id="zcode", name="ZCode", model="GLM-5.3", reasoning_effort="max", model_controllable=True)
        task = SimpleNamespace(models={}, reasoning_effort_overrides={"zcode": "low"})
        effective, info = resolve_task_agent(agent, task)
        self.assertEqual(effective.reasoning_effort, "low")
        self.assertTrue(info["applied"])

    def test_timeout_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = root / "task"
            shutil.copytree(ROOT / "tasks" / "examples" / "dev-smoke", task_dir)
            spec = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
            spec["time_limit_seconds"] = 1
            (task_dir / "task.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            config = {
                "agents": {
                    "slow": {
                        "name": "Slow",
                        "command": ["python3", "-c", "import time; time.sleep(3)"],
                        "prompt_mode": "none",
                        "timeout_grace_seconds": 0,
                    }
                }
            }
            config_path = root / "agents.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            record = run_task(
                RunOptions(
                    task_path=task_dir,
                    agent_id="slow",
                    config_path=config_path,
                    out_dir=root / "runs",
                    timeout_override=0.5,
                )
            )
            self.assertEqual(record["outcome"], "timeout")
            self.assertLess(record["elapsed_seconds"], 3.0)

    def test_manual_run_then_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = {"agents": {"manual": {"name": "Manual", "builtin": "manual"}}}
            config_path = root / "agents.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            record = run_task(
                RunOptions(
                    task_path=ROOT / "tasks" / "examples" / "dev-smoke",
                    agent_id="manual",
                    config_path=config_path,
                    out_dir=root / "runs",
                )
            )
            self.assertEqual(record["outcome"], "awaiting_review")
            self.assertIsNone(record["task_score"])
            run_dir = root / "runs" / record["run_id"]
            self.assertTrue((run_dir / "workspace" / "MANUAL_RUN.md").is_file())

            shutil.copy2(
                ROOT / "tasks" / "examples" / "dev-smoke" / "solution" / "hello.txt",
                run_dir / "workspace" / "hello.txt",
            )
            verified = verify_run(run_dir)
            self.assertEqual(verified["outcome"], "passed")
            self.assertEqual(verified["task_score"], 100.0)


class SeedPropagationTests(unittest.TestCase):
    def _make_task(self, root: Path) -> Path:
        task_dir = root / "seed-task"
        (task_dir / "fixtures").mkdir(parents=True)
        (task_dir / "prompt.md").write_text("Write the seed to seed.txt.\n", encoding="utf-8")
        (task_dir / "rubric.json").write_text(
            json.dumps(
                {
                    "items": [
                        {"id": "seed", "title": "seed", "required": True, "weight": 1, "description": "seed"}
                    ]
                }
            ),
            encoding="utf-8",
        )
        (task_dir / "verify").mkdir()
        (task_dir / "verify" / "verify.py").write_text(
            "import argparse, json, os\n"
            "from pathlib import Path\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('--workspace')\n"
            "p.add_argument('--result')\n"
            "a = p.parse_args()\n"
            "expected = os.environ.get('EVALKIT_SEED')\n"
            "actual = (Path(a.workspace) / 'seed.txt').read_text().strip() if (Path(a.workspace) / 'seed.txt').is_file() else None\n"
            "Path(a.result).write_text(json.dumps({'checks': [{'id': 'seed', 'passed': actual == expected, 'evidence': {'expected': expected, 'actual': actual}}]}), encoding='utf-8')\n",
            encoding="utf-8",
        )
        (task_dir / "task.json").write_text(
            json.dumps(
                {
                    "schema_version": "0.1",
                    "id": "seed-task",
                    "version": "0.1",
                    "category": "development",
                    "axis": "delivery",
                    "title": "Seed propagation",
                    "time_limit_seconds": 60,
                    "points": 1,
                    "advanced": False,
                    "media_floor": False,
                    "scored_only": False,
                    "prompt_file": "prompt.md",
                    "fixtures_dir": "fixtures",
                    "setup": [],
                    "verification": {
                        "mode": "command",
                        "commands": [
                            {
                                "name": "default",
                                "command": [
                                    "python3",
                                    "verify/verify.py",
                                    "--workspace",
                                    "{workspace}",
                                    "--result",
                                    "{output}/verification.json",
                                ],
                                "cwd": "task",
                                "timeout_seconds": 60,
                                "result_file": "{output}/verification.json",
                            }
                        ],
                    },
                    "scoring": {
                        "strategy": "weighted",
                        "rubric_file": "rubric.json",
                        "pass_rule": "all_required",
                    },
                    "media": {},
                }
            ),
            encoding="utf-8",
        )
        return task_dir

    def _make_config(self, root: Path) -> Path:
        config_path = root / "agents.json"
        config_path.write_text(
            json.dumps(
                {
                    "agents": {
                        "seed-probe": {
                            "name": "Seed probe",
                            "command": ["/bin/sh", "-c", 'printf %s "$EVALKIT_SEED" > seed.txt'],
                            "prompt_mode": "stdin",
                            "shell": False,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        return config_path

    def test_seed_reaches_agent_and_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = self._make_task(root)
            config_path = self._make_config(root)
            record = run_task(
                RunOptions(
                    task_path=task_dir,
                    agent_id="seed-probe",
                    config_path=config_path,
                    out_dir=root / "runs",
                    seed=12345,
                )
            )
            self.assertEqual(record["seed"], 12345)
            self.assertEqual(record["outcome"], "passed")
            self.assertEqual((Path(record["artifacts"]["workspace"]) / "seed.txt").read_text(), "12345")
            evidence = record["acceptance"][0]["evidence"]
            self.assertEqual(evidence["expected"], "12345")
            self.assertEqual(evidence["actual"], "12345")

    def test_seed_falls_back_to_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = self._make_task(root)
            config_path = self._make_config(root)
            previous = os.environ.get("EVALKIT_SEED")
            os.environ["EVALKIT_SEED"] = "99"
            try:
                record = run_task(
                    RunOptions(
                        task_path=task_dir,
                        agent_id="seed-probe",
                        config_path=config_path,
                        out_dir=root / "runs",
                    )
                )
            finally:
                if previous is None:
                    os.environ.pop("EVALKIT_SEED", None)
                else:
                    os.environ["EVALKIT_SEED"] = previous
            self.assertEqual(record["seed"], 99)
            self.assertEqual(record["outcome"], "passed")

    def test_invalid_environment_seed_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = self._make_task(root)
            config_path = self._make_config(root)
            previous = os.environ.get("EVALKIT_SEED")
            os.environ["EVALKIT_SEED"] = "not-an-int"
            try:
                with self.assertRaises(ValueError):
                    run_task(
                        RunOptions(
                            task_path=task_dir,
                            agent_id="seed-probe",
                            config_path=config_path,
                            out_dir=root / "runs",
                        )
                    )
            finally:
                if previous is None:
                    os.environ.pop("EVALKIT_SEED", None)
                else:
                    os.environ["EVALKIT_SEED"] = previous


class DatasetVariantTests(unittest.TestCase):
    def _make_task(self, root: Path) -> Path:
        task_dir = root / "dataset-task"
        for name, value in (("fixtures", "base"), ("fixtures-easy", "easy"), ("fixtures-hard", "hard")):
            fixtures = task_dir / name
            fixtures.mkdir(parents=True)
            (fixtures / "mode.txt").write_text(value, encoding="utf-8")
        (task_dir / "prompt.md").write_text("BASE PROMPT\n", encoding="utf-8")
        (task_dir / "prompt-hard.md").write_text("HARD PROMPT\n", encoding="utf-8")
        (task_dir / "rubric.json").write_text(
            json.dumps({"items": [{"id": "mode", "title": "mode", "required": True, "weight": 1, "description": "mode"}]}),
            encoding="utf-8",
        )
        (task_dir / "verify").mkdir()
        (task_dir / "verify" / "verify.py").write_text(
            "import argparse, json, os\n"
            "from pathlib import Path\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('--workspace')\n"
            "p.add_argument('--result')\n"
            "a = p.parse_args()\n"
            "ws = Path(a.workspace)\n"
            "expected = os.environ.get('EVALKIT_DATASET')\n"
            "fixture = (ws / 'mode.txt').read_text().strip()\n"
            "agent_seen = (ws / 'dataset.txt').read_text().strip() if (ws / 'dataset.txt').is_file() else None\n"
            "out = {'checks': [{'id': 'mode', 'passed': expected == fixture == agent_seen, 'evidence': {'env': expected, 'fixture': fixture, 'agent': agent_seen}}]}\n"
            "Path(a.result).write_text(json.dumps(out), encoding='utf-8')\n",
            encoding="utf-8",
        )
        (task_dir / "task.json").write_text(
            json.dumps(
                {
                    "schema_version": "0.1",
                    "id": "dataset-task",
                    "version": "0.1",
                    "category": "development",
                    "axis": "delivery",
                    "title": "Base variant",
                    "time_limit_seconds": 60,
                    "points": 3,
                    "advanced": False,
                    "media_floor": False,
                    "scored_only": False,
                    "prompt_file": "prompt.md",
                    "fixtures_dir": "fixtures",
                    "setup": [],
                    "datasets": {
                        "easy": {"fixtures_dir": "fixtures-easy"},
                        "hard": {
                            "fixtures_dir": "fixtures-hard",
                            "prompt_file": "prompt-hard.md",
                            "points": 7,
                            "title": "Hard variant",
                        },
                    },
                    "verification": {
                        "mode": "command",
                        "commands": [
                            {
                                "name": "default",
                                "command": [
                                    "python3",
                                    "verify/verify.py",
                                    "--workspace",
                                    "{workspace}",
                                    "--result",
                                    "{output}/verification.json",
                                ],
                                "cwd": "task",
                                "timeout_seconds": 60,
                                "result_file": "{output}/verification.json",
                            }
                        ],
                    },
                    "scoring": {
                        "strategy": "weighted",
                        "rubric_file": "rubric.json",
                        "pass_rule": "all_required",
                    },
                    "media": {},
                }
            ),
            encoding="utf-8",
        )
        return task_dir

    def _make_config(self, root: Path) -> Path:
        config_path = root / "agents.json"
        config_path.write_text(
            json.dumps(
                {
                    "agents": {
                        "dataset-probe": {
                            "name": "Dataset probe",
                            "command": ["/bin/sh", "-c", 'printf %s "$EVALKIT_DATASET" > dataset.txt'],
                            "prompt_mode": "stdin",
                            "shell": False,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        return config_path

    def test_dataset_selects_fixtures_prompt_points_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = self._make_task(root)
            config_path = self._make_config(root)
            record = run_task(
                RunOptions(
                    task_path=task_dir,
                    agent_id="dataset-probe",
                    config_path=config_path,
                    out_dir=root / "runs",
                    dataset="hard",
                )
            )
            self.assertEqual(record["dataset"], "hard")
            self.assertEqual(record["outcome"], "passed")
            self.assertEqual(record["task_points"], 7)
            self.assertEqual(record["task_title"], "Hard variant")
            run_dir = root / "runs" / record["run_id"]
            self.assertIn("HARD PROMPT", (run_dir / "prompt.md").read_text(encoding="utf-8"))
            evidence = record["acceptance"][0]["evidence"]
            self.assertEqual(evidence, {"env": "hard", "fixture": "hard", "agent": "hard"})

    def test_unknown_dataset_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = self._make_task(root)
            config_path = self._make_config(root)
            with self.assertRaises(ValueError):
                run_task(
                    RunOptions(
                        task_path=task_dir,
                        agent_id="dataset-probe",
                        config_path=config_path,
                        out_dir=root / "runs",
                        dataset="missing",
                    )
                )

    def test_run_suite_passes_dataset_to_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = self._make_task(root)
            config_path = self._make_config(root)
            suite = root / "suite.json"
            suite.write_text(json.dumps({"id": "dataset-suite", "tasks": ["dataset-task"]}), encoding="utf-8")
            records = run_suite(
                suite,
                root,
                "dataset-probe",
                config_path,
                root / "runs",
                dataset="hard",
            )
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["dataset"], "hard")
            self.assertEqual(records[0]["task_title"], "Hard variant")
            self.assertEqual(records[0]["outcome"], "passed")


if __name__ == "__main__":
    unittest.main()
