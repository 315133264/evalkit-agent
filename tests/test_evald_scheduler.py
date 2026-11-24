from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from evald.config import ServiceConfig
from evald.db import session
from evald.models import JobCreate, JobState, RunState
from evald.service import EvaldService

ROOT = Path(__file__).resolve().parents[1]


class SchedulerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.config = ServiceConfig(
            root=ROOT,
            db_path=self.tmp_path / "evald.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
            scheduler={
                "default_capacity": 1,
                "resources": {
                    "perf": {"capacity": 1},
                    "desktop": {"capacity": 1},
                    "network": {"capacity": 4},
                },
            },
        )
        self.service = EvaldService(self.config)
        self.service.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_agents(self, agents: dict) -> Path:
        path = self.tmp_path / "agents.json"
        path.write_text(json.dumps({"agents": agents}), encoding="utf-8")
        return path

    def test_perf_resource_is_global(self) -> None:
        agents = json.loads((ROOT / "configs" / "agents.json").read_text(encoding="utf-8"))["agents"]
        agents["codex"]["capabilities"] = {"kind": "cli", "resources": [], "max_concurrency": 2}
        config = ServiceConfig(
            root=ROOT,
            db_path=self.tmp_path / "perf.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=self.write_agents(agents),
            scheduler={"default_capacity": 1, "resources": {"perf": {"capacity": 1}}},
        )
        service = EvaldService(config)
        service.init()
        job, _ = service.submit_job(JobCreate(suite="performance", agents=["codex"]))
        self.assertIn("perf", job.manifest.task_resources["x5-cache-opt"])
        self.assertIn("perf", job.manifest.task_resources["d10-performance"])
        first = service.claim_next_run("w1")
        self.assertIsNotNone(first)
        service = EvaldService(replace(config, tasks_dir=self.tmp_path / "missing-task-catalog"))
        self.assertIsNone(service.claim_next_run("w2"))
        service.transition_run(first.id, RunState.SCORED, score=100.0, outcome="passed")
        second = service.claim_next_run("w2")
        self.assertIsNotNone(second)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(service.get_job(job.id).state, JobState.RUNNING)

    def test_desktop_resource_lock(self) -> None:
        agents = {
            "desk1": {
                "name": "Desk 1",
                "builtin": "dryrun",
                "capabilities": {"kind": "desktop", "resources": ["desktop"], "max_concurrency": 1},
            },
            "desk2": {
                "name": "Desk 2",
                "builtin": "dryrun",
                "capabilities": {"kind": "desktop", "resources": ["desktop"], "max_concurrency": 1},
            },
        }
        config = ServiceConfig(
            root=ROOT,
            db_path=self.tmp_path / "desktop.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=self.write_agents(agents),
            scheduler={"default_capacity": 1, "resources": {"desktop": {"capacity": 1}}},
        )
        service = EvaldService(config)
        service.init()
        job, _ = service.submit_job(JobCreate(suite="media-visual", agents=["desk1", "desk2"]))
        first = service.claim_next_run("w1")
        self.assertIsNotNone(first)
        self.assertIsNone(service.claim_next_run("w2"))
        service.transition_run(first.id, RunState.SCORED, score=100.0, outcome="passed")
        second = service.claim_next_run("w2")
        self.assertIsNotNone(second)
        self.assertNotEqual(first.agent, second.agent)

    def test_claim_uses_each_jobs_agent_limits_and_resources(self) -> None:
        agent = {"builtin": "dryrun", "capabilities": {"resources": ["desktop"], "max_concurrency": 1}}
        config = replace(self.config, agents_config=self.write_agents({"candidate": agent}))
        service = EvaldService(config)
        old, _ = service.submit_job(JobCreate(suite="media-visual", agents=["candidate"], repeats=2, priority=10))
        agent["capabilities"] = {"resources": ["gpu"], "max_concurrency": 2}
        self.write_agents({"candidate": agent})
        new, _ = service.submit_job(JobCreate(suite="media-visual", agents=["candidate"], repeats=2))
        config.agents_config.unlink()
        service = EvaldService(config)

        self.assertEqual(service.claim_next_run().job_id, old.id)
        self.assertEqual(service.claim_next_run().job_id, new.id)
        self.assertIsNone(service.claim_next_run())
        for job, resource in ((old, "desktop"), (new, "gpu")):
            claims = [event for event in service.list_events(job.id) if event.type == "run.claimed"]
            self.assertEqual(claims[0].payload["resources"], [resource])

    def test_legacy_manifest_uses_live_resources(self) -> None:
        agent = {"builtin": "dryrun", "capabilities": {"resources": ["desktop"]}}
        config = replace(self.config, agents_config=self.write_agents({"candidate": agent}))
        service = EvaldService(config)
        job, _ = service.submit_job(JobCreate(suite="media-visual", agents=["candidate"]))
        old_manifest = job.manifest.model_dump(exclude={"inputs_version", "task_resources"})
        with session(config.db_path) as conn:
            conn.execute("UPDATE jobs SET manifest_json = ? WHERE id = ?", (json.dumps(old_manifest), job.id))
        agent["capabilities"]["resources"] = ["network"]
        self.write_agents({"candidate": agent})
        self.assertEqual(service.claim_next_run().job_id, job.id)
        claims = [event for event in service.list_events(job.id) if event.type == "run.claimed"]
        self.assertEqual(claims[0].payload["resources"], ["network"])

    def test_quota_block_skips_agent(self) -> None:
        service = self.service
        service.block_agent("kimi", error_class="blocked_quota", cooldown_seconds=18000, reason="usage limit")
        job, _ = service.submit_job(JobCreate(suite="media-visual", agents=["kimi"]))
        self.assertIsNone(service.claim_next_run("w"))
        state = service.get_agent_state("kimi")
        self.assertEqual(state.state, "quota_blocked")
        service.clear_agent("kimi")
        self.assertIsNotNone(service.claim_next_run("w"))

    def test_auth_block_requires_clear(self) -> None:
        config = replace(self.config, agents_config=self.write_agents({"codex": {"builtin": "dryrun"}}))
        service = EvaldService(config)
        service.submit_job(JobCreate(suite="media-visual", agents=["codex"]))
        config.agents_config.unlink()
        service.block_agent("codex", error_class="blocked_auth", requires_action=True, reason="token rejected")
        self.assertIsNone(service.claim_next_run("w"))
        self.assertEqual(service.get_agent_state("codex").state, "auth_blocked")
        service.clear_agent("codex")
        self.assertIsNotNone(service.claim_next_run("w"))

    def test_agent_state_list(self) -> None:
        states = self.service.agent_states()
        self.assertGreaterEqual(len(states), 4)
        self.assertTrue(all(state.state == "ready" for state in states))


if __name__ == "__main__":
    unittest.main()
