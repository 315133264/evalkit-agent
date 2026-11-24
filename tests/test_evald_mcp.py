from __future__ import annotations

import json
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evald.config import ServiceConfig
from evald.mcp_server import McpServer
from evald.service import EvaldService

ROOT = Path(__file__).resolve().parents[1]


class McpServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ServiceConfig(
            root=ROOT,
            db_path=Path(self.tmp.name) / "evald.db",
            suites_dir=ROOT / "suites",
            tasks_dir=ROOT / "tasks",
            agents_config=ROOT / "configs" / "agents.json",
            tiers_config=ROOT / "configs" / "tiers.json",
        )
        self.service = EvaldService(self.config)
        self.service.init()
        self.server = McpServer(self.service)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def request(self, method: str, params: dict | None = None, request_id: int = 1):
        return self.server.handle(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
        )

    def tool(self, name: str, arguments: dict):
        response = self.request("tools/call", {"name": name, "arguments": arguments})
        self.assertIn("result", response)
        result = response["result"]
        self.assertFalse(result.get("isError", False), result)
        return json.loads(result["content"][0]["text"])

    def test_initialize_and_tools(self) -> None:
        init = self.request("initialize", {"protocolVersion": "2024-11-05"})
        self.assertEqual(init["result"]["serverInfo"]["name"], "evald")
        self.assertIn("tools", init["result"]["capabilities"])
        tools = self.request("tools/list")["result"]["tools"]
        names = {tool["name"] for tool in tools}
        for expected in (
            "eval_submit_suite",
            "eval_get_job",
            "eval_get_progress",
            "eval_get_report",
            "eval_catalog",
            "eval_compatibility",
            "eval_agent_states",
        ):
            self.assertIn(expected, names)

    def test_submit_and_read(self) -> None:
        submitted = self.tool(
            "eval_submit_suite",
            {"suite": "media-visual", "agents": ["codex"], "seeds": [42]},
        )
        job_id = submitted["job"]["id"]
        job = self.tool("eval_get_job", {"job_id": job_id})
        self.assertEqual(job["id"], job_id)
        self.assertEqual(job["total_runs"], 1)
        progress = self.tool("eval_get_progress", {"job_id": job_id})
        self.assertEqual(progress["total"], 1)
        self.assertEqual(progress["queued"], 1)
        self.assertFalse(progress["terminal"])
        report = self.tool("eval_get_report", {"job_id": job_id})
        self.assertEqual(report["run_count"], 1)
        catalog = self.tool("eval_catalog", {})
        self.assertGreaterEqual(len(catalog["tasks"]), 38)
        states = self.tool("eval_agent_states", {})
        self.assertTrue(any(item["agent"] == "codex" for item in states))

    def test_compatibility(self) -> None:
        first = self.tool("eval_submit_suite", {"suite": "media-visual", "agents": ["codex"]})
        second = self.tool("eval_submit_suite", {"suite": "media-visual", "agents": ["codex"]})
        result = self.tool(
            "eval_compatibility",
            {"job_ids": [first["job"]["id"], second["job"]["id"]]},
        )
        self.assertTrue(result["comparable"])

    def test_resources(self) -> None:
        resources = self.request("resources/list")["result"]["resources"]
        uris = {item["uri"] for item in resources}
        self.assertIn("eval://catalog", uris)
        content = self.request("resources/read", {"uri": "eval://catalog"})["result"]["contents"][0]
        self.assertEqual(content["mimeType"], "application/json")
        self.assertIn("suites", json.loads(content["text"]))
        unknown = self.request("resources/read", {"uri": "eval://nope"})
        self.assertIn("error", unknown)

    def test_agent_state_tools(self) -> None:
        self.service.block_agent(
            "codex", error_class="blocked_auth", requires_action=True, reason="token"
        )
        states = self.tool("eval_agent_states", {})
        codex = next(item for item in states if item["agent"] == "codex")
        self.assertEqual(codex["state"], "auth_blocked")
        cleared = self.tool("eval_clear_agent", {"agent": "codex"})
        self.assertEqual(cleared["state"], "ready")

    def test_tool_error(self) -> None:
        missing = self.request("tools/call", {"name": "eval_get_job", "arguments": {"job_id": "missing"}})
        self.assertTrue(missing["result"]["isError"])
        unknown = self.request("tools/call", {"name": "nope", "arguments": {}})
        self.assertTrue(unknown["result"]["isError"])
        bad_suite = self.request(
            "tools/call",
            {"name": "eval_submit_suite", "arguments": {"suite": "nope", "agents": ["codex"]}},
        )
        self.assertTrue(bad_suite["result"]["isError"])

    def test_stdio_roundtrip(self) -> None:
        config_path = Path(self.tmp.name) / "service.json"
        config_path.write_text(
            json.dumps(
                {
                    "root": str(ROOT),
                    "db_path": str(Path(self.tmp.name) / "stdio.db"),
                    "tasks_dir": "tasks",
                    "suites_dir": "suites",
                    "agents_config": "configs/agents.json",
                    "tiers_config": "configs/tiers.json",
                }
            ),
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [sys.executable, "-m", "evald", "mcp", "--config", str(config_path)],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.assertIsNotNone(proc.stdin)
        self.assertIsNotNone(proc.stdout)

        def send(message: dict) -> dict:
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()
            ready, _, _ = select.select([proc.stdout], [], [], 10)
            self.assertTrue(ready, "timed out waiting for MCP response")
            return json.loads(proc.stdout.readline())

        try:
            init = send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            self.assertEqual(init["result"]["serverInfo"]["name"], "evald")
            tools = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            self.assertTrue(tools["result"]["tools"])
            result = send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "eval_catalog", "arguments": {}},
                }
            )
            payload = json.loads(result["result"]["content"][0]["text"])
            self.assertGreaterEqual(len(payload["suites"]), 20)
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)
            proc.stdout.close()
            proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
