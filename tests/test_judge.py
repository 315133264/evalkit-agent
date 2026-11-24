from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evalkit.judge import judge_report, parse_judge_output, run_judge, write_judge_packet
from evalkit.runner import RunOptions, run_task

ROOT = Path(__file__).resolve().parents[1]


class JudgeTests(unittest.TestCase):
    def _run(self, tmp: str) -> Path:
        out = Path(tmp) / "runs"
        record = run_task(
            RunOptions(
                task_path=ROOT / "tasks" / "examples" / "dev-smoke",
                agent_id="dryrun",
                config_path=ROOT / "configs" / "agents.example.json",
                out_dir=out,
            )
        )
        return out / record["run_id"]

    def test_packet_is_anonymized_and_has_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run(tmp)
            packet = write_judge_packet(run_dir)
            self.assertEqual(packet["task"]["id"], "dev-smoke")
            self.assertTrue(packet["dimensions"])
            self.assertTrue(packet["blind_id"])
            self.assertNotIn("candidate", packet)
            record = json.loads((run_dir / "run-record.json").read_text(encoding="utf-8"))
            candidate = str(record.get("candidate") or "")
            if candidate:
                self.assertNotIn(candidate, json.dumps(packet, ensure_ascii=False))
            prompt = (run_dir / "judge-prompt.md").read_text(encoding="utf-8")
            self.assertIn("independent evaluator", prompt)
            self.assertIn("Output schema", prompt)

    def test_packet_and_prompt_anonymize_verifier_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run(tmp)
            verification_path = run_dir / "verification.json"
            verification = json.loads(verification_path.read_text(encoding="utf-8"))
            check = verification["checks"][0]
            check["notes"] = f"See {run_dir}/output/capture.png for details"
            verification["metrics"]["artifacts"] = [{"path": f"{run_dir}/output/details.json"}]
            verification_path.write_text(json.dumps(verification), encoding="utf-8")

            packet = write_judge_packet(run_dir)
            self.assertEqual(packet["verification"]["checks"][0]["evidence"], "workspace/hello.txt")
            for name in ("judge-packet.json", "judge-prompt.md"):
                with self.subTest(artifact=name):
                    text = (run_dir / name).read_text(encoding="utf-8")
                    self.assertNotIn(tmp, text)
                    self.assertNotIn(run_dir.name, text)
                    self.assertIn("See output/capture.png for details", text)
                    self.assertIn("output/details.json", text)
            self.assertEqual(json.loads(verification_path.read_text(encoding="utf-8")), verification)

    def test_parse_judge_output_accepts_fenced_json(self) -> None:
        payload = {
            "schema_version": "0.1",
            "blind_id": "abc",
            "task_id": "dev-smoke",
            "dimensions": [{"id": "correctness", "score": 4, "confidence": 0.8, "evidence": ["x"], "rationale": "ok"}],
            "red_flags": [],
            "overall": {"score": 85, "confidence": 0.8, "summary": "ok", "recommendation": "accept"},
        }
        parsed = parse_judge_output("```json\n" + json.dumps(payload) + "\n```")
        self.assertEqual(parsed["overall"]["score"], 85)

    def test_parse_judge_output_rejects_bad_schema(self) -> None:
        payload = {
            "schema_version": "0.1",
            "blind_id": "abc",
            "task_id": "dev-smoke",
            "dimensions": [{"id": "correctness", "score": 9, "confidence": 0.8, "evidence": [], "rationale": "x"}],
            "red_flags": [],
            "overall": {"score": 85, "confidence": 0.8, "summary": "ok", "recommendation": "accept"},
        }
        with self.assertRaises(ValueError):
            parse_judge_output(json.dumps(payload))

    def test_run_judge_with_fake_command_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run(tmp)
            scores = {
                "schema_version": "0.1",
                "blind_id": "blind",
                "task_id": "dev-smoke",
                "dimensions": [
                    {"id": "correctness", "score": 4, "confidence": 0.9, "evidence": ["verification"], "rationale": "ok"}
                ],
                "red_flags": [{"type": "other", "severity": "low", "evidence": ["x"], "notes": "test flag"}],
                "overall": {"score": 88, "confidence": 0.9, "summary": "good", "recommendation": "accept"},
                "limitations": [],
            }
            config = Path(tmp) / "judge.json"
            config.write_text(
                json.dumps(
                    {
                        "judge": {
                            "name": "fake",
                            "command": ["python3", "-c", "import json,sys; print(json.dumps(" + json.dumps(scores) + "))"],
                            "prompt_mode": "stdin",
                            "timeout_seconds": 60,
                        }
                    }
                ),
                encoding="utf-8",
            )
            result = run_judge(run_dir, config)
            self.assertEqual(result["scores"]["overall"]["score"], 88)
            self.assertTrue((run_dir / "judge-scores.json").is_file())
            self.assertTrue((run_dir / "judge-review.md").is_file())
            record = json.loads((run_dir / "run-record.json").read_text(encoding="utf-8"))
            self.assertEqual(record["judge"]["overall"]["score"], 88)
            self.assertEqual(len(record["judge"]["red_flags"]), 1)

            report = judge_report(run_dir.parent, Path(tmp) / "ai-review")
            self.assertEqual(len(report["rows"]), 1)
            self.assertEqual(report["rows"][0]["judge_score"], 88)
            self.assertEqual(report["dimension_averages"]["correctness"], 4.0)
            self.assertTrue((Path(tmp) / "ai-review" / "summary.md").is_file())

    def test_packet_uses_dataset_prompt_and_fixtures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = root / "dataset-judge"
            task_dir.mkdir()
            for name, content in (("fixtures", "base"), ("fixtures-hard", "hard")):
                (task_dir / name).mkdir()
                (task_dir / name / "mode.txt").write_text(content, encoding="utf-8")
            (task_dir / "prompt.md").write_text("BASE PROMPT\n", encoding="utf-8")
            (task_dir / "prompt-hard.md").write_text("HARD PROMPT\n", encoding="utf-8")
            (task_dir / "rubric.json").write_text(
                json.dumps({"items": [{"id": "mode", "title": "mode", "required": True, "weight": 1}]}),
                encoding="utf-8",
            )
            (task_dir / "verify").mkdir()
            (task_dir / "verify" / "verify.py").write_text(
                "import argparse, json\nfrom pathlib import Path\n"
                "p=argparse.ArgumentParser(); p.add_argument('--workspace'); p.add_argument('--result'); a=p.parse_args()\n"
                "Path(a.result).write_text(json.dumps({'checks':[{'id':'mode','passed':True}]}))\n",
                encoding="utf-8",
            )
            (task_dir / "task.json").write_text(
                json.dumps(
                    {
                        "schema_version": "0.1",
                        "id": "dataset-judge",
                        "version": "0.1",
                        "category": "development",
                        "axis": "delivery",
                        "title": "Dataset judge",
                        "time_limit_seconds": 60,
                        "points": 1,
                        "prompt_file": "prompt.md",
                        "fixtures_dir": "fixtures",
                        "datasets": {
                            "hard": {"fixtures_dir": "fixtures-hard", "prompt_file": "prompt-hard.md"}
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
            config = root / "agents.json"
            config.write_text(
                json.dumps(
                    {
                        "agents": {
                            "probe": {
                                "name": "Probe",
                                "command": ["/bin/sh", "-c", "printf %s \"$EVALKIT_DATASET\" > mode.txt"],
                                "prompt_mode": "stdin",
                                "shell": False,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            record = run_task(
                RunOptions(
                    task_path=task_dir,
                    agent_id="probe",
                    config_path=config,
                    out_dir=root / "runs",
                    dataset="hard",
                )
            )
            packet = write_judge_packet(root / "runs" / record["run_id"])
            self.assertIn("HARD PROMPT", packet["task"]["prompt"])
            self.assertEqual(packet["changes"]["modified"], [])
            self.assertEqual(packet["changes"]["added"], [])


if __name__ == "__main__":
    unittest.main()
