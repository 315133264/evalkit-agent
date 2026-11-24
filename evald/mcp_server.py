"""Minimal MCP (Model Context Protocol) stdio server for evald.

Implements the JSON-RPC methods needed by MCP clients: initialize, tools/list,
tools/call, resources/list, resources/read, resources/subscribe and
resources/unsubscribe. It talks to EvaldService directly, so no HTTP hop is
required.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

from . import __version__
from .models import JobCreate
from .service import ConflictError, EvaldService, EvaldValidationError, NotFoundError

PROTOCOL_VERSION = "2024-11-05"
TERMINAL_JOB_STATES = {"completed", "failed", "canceled", "blocked"}


class McpServer:
    def __init__(self, service: EvaldService):
        self.service = service

    # ---- protocol -------------------------------------------------
    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = str(message.get("method") or "")
        request_id = message.get("id")
        params = message.get("params") or {}
        if method == "notifications/initialized" or method == "notifications/cancelled":
            return None
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                    "capabilities": {
                        "tools": {},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": "evald", "version": __version__},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self._tools()}
            elif method == "tools/call":
                result = self._call_tool(str(params.get("name") or ""), params.get("arguments") or {})
            elif method == "resources/list":
                result = {"resources": self._resources()}
            elif method == "resources/read":
                result = {"contents": [self._read_resource(str(params.get("uri") or ""))]}
            else:
                return self._error(request_id, -32601, f"method not found: {method}")
            if request_id is None:
                return None
            return {"jsonrpc": "2.0", "id": request_id, "result": result}
        except Exception as exc:  # noqa: BLE001
            if request_id is None:
                return None
            return self._error(request_id, -32603, str(exc))

    @staticmethod
    def _error(request_id, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    # ---- tools ----------------------------------------------------
    @staticmethod
    def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": properties, "required": required, "additionalProperties": True}

    def _tools(self) -> list[dict[str, Any]]:
        job_id = {"type": "string"}
        return [
            {
                "name": "eval_submit_suite",
                "description": "Submit an evaluation campaign (suite x agents x seeds) and return a job id immediately.",
                "inputSchema": self._schema(
                    {
                        "suite": {"type": "string"},
                        "agents": {"type": "array", "items": {"type": "string"}},
                        "seeds": {"type": "array", "items": {"type": "integer"}},
                        "dataset": {"type": ["string", "null"]},
                        "repeats": {"type": "integer"},
                        "priority": {"type": "integer"},
                        "note": {"type": "string"},
                        "idempotency_key": {"type": ["string", "null"]},
                    },
                    ["suite", "agents"],
                ),
            },
            {
                "name": "eval_get_job",
                "description": "Get job state, counts and manifest snapshot.",
                "inputSchema": self._schema({"job_id": job_id}, ["job_id"]),
            },
            {
                "name": "eval_wait_job",
                "description": "Wait up to timeout_seconds for a job to finish, fail, cancel or block.",
                "inputSchema": self._schema(
                    {"job_id": job_id, "timeout_seconds": {"type": "integer"}, "poll_seconds": {"type": "number"}},
                    ["job_id"],
                ),
            },
            {
                "name": "eval_list_jobs",
                "description": "List jobs, newest first.",
                "inputSchema": self._schema({"state": {"type": "string"}, "limit": {"type": "integer"}}, []),
            },
            {
                "name": "eval_list_runs",
                "description": "List runs with optional job/agent/task/state filters.",
                "inputSchema": self._schema(
                    {
                        "job_id": {"type": "string"},
                        "state": {"type": "string"},
                        "agent": {"type": "string"},
                        "task": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    [],
                ),
            },
            {
                "name": "eval_get_progress",
                "description": "Return staged progress: counts, percent, per-agent/task breakdown and recent results. Use this for polling instead of push notifications.",
                "inputSchema": self._schema(
                    {"job_id": {"type": "string"}, "recent_limit": {"type": "integer"}},
                    [],
                ),
            },
            {
                "name": "eval_get_report",
                "description": "Get a compact report: counts, per-agent summary, run rows and manifest.",
                "inputSchema": self._schema({"job_id": job_id}, ["job_id"]),
            },
            {
                "name": "eval_compatibility",
                "description": "Check whether jobs are comparable from their frozen manifests.",
                "inputSchema": self._schema(
                    {"job_ids": {"type": "array", "items": {"type": "string"}},
                     "require_same_agent_configs": {"type": "boolean"}},
                    ["job_ids"],
                ),
            },
            {
                "name": "eval_catalog",
                "description": "List suites, agents, tasks and capabilities.",
                "inputSchema": self._schema({}, []),
            },
            {
                "name": "eval_agent_states",
                "description": "Show quota/auth/cooldown state for every configured agent.",
                "inputSchema": self._schema({}, []),
            },
            {
                "name": "eval_clear_agent",
                "description": "Clear a quota/auth/cooldown block for an agent.",
                "inputSchema": self._schema({"agent": {"type": "string"}}, ["agent"]),
            },
            {
                "name": "eval_cancel_job",
                "description": "Cancel a job's unfinished runs.",
                "inputSchema": self._schema({"job_id": job_id}, ["job_id"]),
            },
            {
                "name": "eval_retry_run",
                "description": "Requeue one failed/blocked/canceled run.",
                "inputSchema": self._schema({"run_id": {"type": "string"}}, ["run_id"]),
            },
            {
                "name": "eval_recover_runs",
                "description": "Requeue active runs whose worker heartbeat is stale.",
                "inputSchema": self._schema({"stale_seconds": {"type": "integer"}}, []),
            },
        ]

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "eval_submit_suite":
                payload = JobCreate(
                    suite=str(args["suite"]),
                    agents=[str(x) for x in args.get("agents") or []],
                    seeds=[int(x) for x in (args.get("seeds") or [42])],
                    dataset=args.get("dataset"),
                    repeats=int(args.get("repeats") or 1),
                    priority=int(args.get("priority") or 0),
                    note=str(args.get("note") or ""),
                    idempotency_key=args.get("idempotency_key"),
                )
                job, created = self.service.submit_job(payload)
                result = {"job": job.model_dump(mode="json"), "created": created}
            elif name == "eval_get_job":
                result = self.service.get_job(str(args["job_id"])).model_dump(mode="json")
            elif name == "eval_wait_job":
                result = self._wait_job(
                    str(args["job_id"]),
                    float(args.get("timeout_seconds") or 30),
                    float(args.get("poll_seconds") or 2),
                )
            elif name == "eval_list_jobs":
                result = [
                    job.model_dump(mode="json")
                    for job in self.service.list_jobs(
                        state=args.get("state"), limit=int(args.get("limit") or 100)
                    )
                ]
            elif name == "eval_list_runs":
                result = [
                    run.model_dump(mode="json")
                    for run in self.service.list_runs(
                        job_id=args.get("job_id"),
                        state=args.get("state"),
                        agent=args.get("agent"),
                        task=args.get("task"),
                        limit=int(args.get("limit") or 500),
                    )
                ]
            elif name == "eval_get_progress":
                job_id = args.get("job_id")
                if job_id:
                    result = self.service.get_job_progress(
                        str(job_id), recent_limit=int(args.get("recent_limit") or 20)
                    ).model_dump(mode="json")
                else:
                    result = [
                        item.model_dump(mode="json")
                        for item in self.service.active_job_progress(limit=50)
                    ]
            elif name == "eval_get_report":
                result = self._report(str(args["job_id"]))
            elif name == "eval_compatibility":
                result = self.service.check_compatibility(
                    [str(x) for x in args["job_ids"]],
                    require_same_agent_configs=bool(args.get("require_same_agent_configs", False)),
                ).model_dump(mode="json")
            elif name == "eval_catalog":
                result = self.service.catalog().model_dump(mode="json")
            elif name == "eval_agent_states":
                result = [state.model_dump(mode="json") for state in self.service.agent_states()]
            elif name == "eval_clear_agent":
                result = self.service.clear_agent(str(args["agent"])).model_dump(mode="json")
            elif name == "eval_cancel_job":
                result = self.service.cancel_job(str(args["job_id"])).model_dump(mode="json")
            elif name == "eval_retry_run":
                result = self.service.retry_run(str(args["run_id"])).model_dump(mode="json")
            elif name == "eval_recover_runs":
                stale = int(args.get("stale_seconds") or 600)
                recovered = self.service.recover_stale_runs(stale_seconds=stale)
                result = {"recovered": recovered, "count": len(recovered)}
            else:
                return {"content": [{"type": "text", "text": f"unknown tool: {name}"}], "isError": True}
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except (NotFoundError, ConflictError, EvaldValidationError, KeyError, ValueError) as exc:
            return {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}
        except Exception as exc:  # noqa: BLE001
            return {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}

    def _wait_job(self, job_id: str, timeout_seconds: float, poll_seconds: float) -> dict[str, Any]:
        deadline = time.monotonic() + max(0.0, min(timeout_seconds, 300.0))
        while True:
            job = self.service.get_job(job_id)
            if job.state.value in TERMINAL_JOB_STATES or time.monotonic() >= deadline:
                return job.model_dump(mode="json")
            time.sleep(max(0.2, min(poll_seconds, 10.0)))

    def _report(self, job_id: str) -> dict[str, Any]:
        [job], runs = self.service.report_snapshot([job_id])
        by_agent: dict[str, dict[str, Any]] = {}
        for run in runs:
            item = by_agent.setdefault(run.agent, {"runs": 0, "scored": 0, "failed": 0, "blocked": 0, "scores": []})
            item["runs"] += 1
            if run.state.value == "scored":
                item["scored"] += 1
                if run.score is not None:
                    item["scores"].append(run.score)
            elif run.state.value == "failed":
                item["failed"] += 1
            elif run.state.value == "blocked":
                item["blocked"] += 1
        for item in by_agent.values():
            scores = item.pop("scores")
            item["mean_score"] = round(sum(scores) / len(scores), 2) if scores else None
        return {
            "job": job.model_dump(mode="json"),
            "by_agent": by_agent,
            "runs": [run.model_dump(mode="json") for run in runs[:500]],
            "run_count": len(runs),
        }

    # ---- resources ------------------------------------------------
    def _resources(self) -> list[dict[str, str]]:
        resources = [
            {"uri": "eval://catalog", "name": "Catalog", "mimeType": "application/json"},
            {"uri": "eval://agents/state", "name": "Agent states", "mimeType": "application/json"},
        ]
        for job in self.service.list_jobs(limit=20):
            resources.append({"uri": f"eval://jobs/{job.id}", "name": f"Job {job.id}", "mimeType": "application/json"})
            resources.append({"uri": f"eval://jobs/{job.id}/progress", "name": f"Progress {job.id}", "mimeType": "application/json"})
        return resources

    def _read_resource(self, uri: str) -> dict[str, Any]:
        if uri == "eval://catalog":
            text = json.dumps(self.service.catalog().model_dump(mode="json"), ensure_ascii=False)
        elif uri == "eval://agents/state":
            text = json.dumps([state.model_dump(mode="json") for state in self.service.agent_states()], ensure_ascii=False)
        elif uri.startswith("eval://jobs/"):
            parts = [part for part in uri[len("eval://jobs/"):].split("/") if part]
            job_id = parts[0]
            job = self.service.get_job(job_id)
            if len(parts) == 1:
                text = json.dumps(job.model_dump(mode="json"), ensure_ascii=False)
            elif parts[1] == "runs":
                text = json.dumps([run.model_dump(mode="json") for run in self.service.list_runs(job_id=job_id, limit=5000)], ensure_ascii=False)
            elif parts[1] == "progress":
                text = json.dumps(self.service.get_job_progress(job_id).model_dump(mode="json"), ensure_ascii=False)
            elif parts[1] == "manifest":
                text = json.dumps(job.manifest.model_dump(mode="json") if job.manifest else None, ensure_ascii=False)
            else:
                raise NotFoundError(f"unknown resource: {uri}")
        else:
            raise NotFoundError(f"unknown resource: {uri}")
        return {"uri": uri, "mimeType": "application/json", "text": text}

    # ---- stdio ----------------------------------------------------
    def _send(self, message: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def serve_stdio(self) -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                self._send(self._error(None, -32700, "parse error"))
                continue
            if not isinstance(message, dict):
                self._send(self._error(None, -32600, "invalid request"))
                continue
            response = self.handle(message)
            if response is not None:
                self._send(response)


def serve(config) -> None:
    service = EvaldService(config)
    service.init()
    McpServer(service).serve_stdio()
