from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from evald.api import create_app
from evald.config import ServiceConfig
from evald.models import RunState
from evalkit.util import write_json

ROOT = Path(__file__).resolve().parents[1]


class EvaldApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.calibration_dir = Path(self.tmp.name) / "calibration"
        config = ServiceConfig(
            root=ROOT,
            db_path=Path(self.tmp.name) / "evald.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
            calibration_dir=self.calibration_dir,
        )
        self.app = create_app(config)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def submit(self, **overrides):
        payload = {
            "suite": "media-visual",
            "agents": ["codex"],
            "seeds": [42],
        }
        payload.update(overrides)
        return self.client.post("/api/jobs", json=payload)

    def test_health_and_catalog(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["ok"])
        catalog = self.client.get("/api/catalog")
        self.assertEqual(catalog.status_code, 200)
        data = catalog.json()
        self.assertTrue(any(item["id"] == "core" for item in data["suites"]))
        self.assertTrue(any(item["id"] == "codex" for item in data["agents"]))
        self.assertGreaterEqual(len(data["tasks"]), 38)

    def test_submit_and_get_job(self) -> None:
        response = self.submit()
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertTrue(body["created"])
        job = body["job"]
        self.assertEqual(job["state"], "queued")
        self.assertEqual(job["total_runs"], 1)
        self.assertEqual(job["counts"]["queued"], 1)
        self.assertEqual(response.headers["x-idempotent"], "false")

        fetched = self.client.get(f"/api/jobs/{job['id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["id"], job["id"])

        runs = self.client.get(f"/api/jobs/{job['id']}/runs")
        self.assertEqual(runs.status_code, 200)
        self.assertEqual(len(runs.json()), 1)
        self.assertEqual(runs.json()[0]["task_id"], "d3-visual")

    def test_idempotent_submit(self) -> None:
        payload = {"idempotency_key": "api-key-1"}
        first = self.submit(**payload)
        second = self.submit(**payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["job"]["id"], second.json()["job"]["id"])
        self.assertFalse(second.json()["created"])
        self.assertEqual(second.headers["x-idempotent"], "true")

    def test_invalid_requests(self) -> None:
        bad_suite = self.submit(suite="no-such-suite")
        self.assertEqual(bad_suite.status_code, 400)
        bad_agent = self.submit(agents=["no-such-agent"])
        self.assertEqual(bad_agent.status_code, 400)
        empty_agents = self.client.post("/api/jobs", json={"suite": "core", "agents": []})
        self.assertEqual(empty_agents.status_code, 422)
        missing_job = self.client.get("/api/jobs/job_missing")
        self.assertEqual(missing_job.status_code, 404)

    def test_cancel_and_retry(self) -> None:
        response = self.submit()
        job_id = response.json()["job"]["id"]
        runs = self.client.get(f"/api/jobs/{job_id}/runs").json()
        run_id = runs[0]["id"]

        canceled = self.client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(canceled.status_code, 200)
        self.assertEqual(canceled.json()["state"], "canceled")
        self.assertEqual(canceled.json()["counts"]["canceled"], 1)

        retried = self.client.post(f"/api/runs/{run_id}/retry")
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json()["state"], "queued")
        self.assertEqual(retried.json()["attempts"], 0)
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}").json()["state"], "queued")
        self.assertEqual(self.app.state.service.claim_next_run("w").attempts, 1)

    def test_cancel_completed_conflict(self) -> None:
        response = self.submit()
        job_id = response.json()["job"]["id"]
        runs = self.client.get(f"/api/jobs/{job_id}/runs").json()
        run_id = runs[0]["id"]
        service = self.app.state.service
        service.transition_run(run_id, RunState.RUNNING)
        service.transition_run(run_id, RunState.SCORED, score=100.0, outcome="passed")
        conflict = self.client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(conflict.status_code, 409)

    def test_storage(self) -> None:
        storage = self.client.get("/api/storage")
        self.assertEqual(storage.status_code, 200)
        data = storage.json()
        self.assertIn("runs_service_bytes", data)
        self.assertIn("warnings", data)
        self.assertTrue(data["db_exists"])

    def test_dashboard_and_calibration(self) -> None:
        write_json(self.calibration_dir / "manifest.json", {"packets": [
            {"calibration_id": "sample-code", "track": "code"},
            {"calibration_id": "sample-media", "track": "media"},
        ]})
        write_json(self.calibration_dir / "labels/sample-code.json", {"overall": 85, "recommendation": "accept"})
        write_json(self.calibration_dir / "labels/sample-media.json", {"overall": None})
        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("evald dashboard", dashboard.text)
        self.assertIn("run disk", dashboard.text)
        summary = self.client.get("/api/calibration/summary")
        self.assertEqual(summary.status_code, 200)
        data = summary.json()
        self.assertEqual((data["total"], data["labeled"], data["in_progress"]), (2, 1, 1))
        self.assertEqual(data["by_track"], {
            "code": {"total": 1, "labeled": 1, "in_progress": 0},
            "media": {"total": 1, "labeled": 0, "in_progress": 1},
        })

    def test_progress(self) -> None:
        response = self.submit()
        job_id = response.json()["job"]["id"]
        progress = self.client.get(f"/api/jobs/{job_id}/progress")
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.json()["total"], 1)
        self.assertEqual(progress.json()["queued"], 1)
        active = self.client.get("/api/progress")
        self.assertEqual(active.status_code, 200)
        self.assertTrue(any(item["job_id"] == job_id for item in active.json()))

    def test_manifest_and_compatibility(self) -> None:
        first = self.submit().json()["job"]
        second = self.submit().json()["job"]
        manifest = self.client.get(f"/api/jobs/{first['id']}/manifest")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest.json()["suite_id"], "media-visual")
        self.assertEqual(len(manifest.json()["tasks"]), 1)
        compat = self.client.post(
            "/api/compatibility",
            json={"job_ids": [first["id"], second["id"]]},
        )
        self.assertEqual(compat.status_code, 200)
        self.assertTrue(compat.json()["comparable"])
        other = self.client.post(
            "/api/jobs",
            json={"suite": "core", "agents": ["codex"], "seeds": [42]},
        ).json()["job"]
        mixed = self.client.post(
            "/api/compatibility",
            json={"job_ids": [first["id"], other["id"]]},
        )
        self.assertFalse(mixed.json()["comparable"])

    def test_agent_state_and_clear(self) -> None:
        states = self.client.get("/api/agents/state")
        self.assertEqual(states.status_code, 200)
        self.assertTrue(any(item["agent"] == "codex" for item in states.json()))
        service = self.app.state.service
        service.block_agent("codex", error_class="blocked_auth", requires_action=True, reason="token")
        blocked = self.client.get("/api/agents/state").json()
        codex = next(item for item in blocked if item["agent"] == "codex")
        self.assertEqual(codex["state"], "auth_blocked")
        cleared = self.client.post("/api/agents/codex/clear")
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()["state"], "ready")
        missing = self.client.post("/api/agents/no-such-agent/clear")
        self.assertEqual(missing.status_code, 404)

    def test_recover_stale_run(self) -> None:
        response = self.submit()
        job_id = response.json()["job"]["id"]
        service = self.app.state.service
        run = service.claim_next_run("w")
        conn = sqlite3.connect(service.config.db_path)
        conn.execute("UPDATE runs SET heartbeat_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (run.id,))
        conn.commit()
        conn.close()
        recovered = self.client.post("/api/runs/recover?stale_seconds=60")
        self.assertEqual(recovered.status_code, 200)
        self.assertEqual(recovered.json()["count"], 1)
        self.assertEqual(self.client.get(f"/api/runs/{run.id}").json()["state"], "queued")
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}").json()["state"], "queued")

    def test_events(self) -> None:
        response = self.submit()
        job_id = response.json()["job"]["id"]
        events = self.client.get(f"/api/events?job_id={job_id}")
        self.assertEqual(events.status_code, 200)
        types = [item["type"] for item in events.json()]
        self.assertIn("job.submitted", types)


if __name__ == "__main__":
    unittest.main()
