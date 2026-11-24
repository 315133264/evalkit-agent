"""Data models for the evald control plane."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class JobState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class RunState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    VERIFYING = "verifying"
    JUDGING = "judging"
    SCORED = "scored"
    BLOCKED = "blocked"
    FAILED = "failed"
    CANCELED = "canceled"


class JobCreate(BaseModel):
    suite: str = Field(min_length=1, max_length=120)
    agents: list[str] = Field(min_length=1)
    seeds: list[int] = Field(default_factory=lambda: [42], min_length=1)
    dataset: str | None = Field(default=None, max_length=120)
    repeats: int = Field(default=1, ge=1, le=20)
    priority: int = Field(default=0, ge=-100, le=100)
    note: str = Field(default="", max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=200)


class JobCounts(BaseModel):
    total: int = 0
    queued: int = 0
    running: int = 0
    scored: int = 0
    failed: int = 0
    blocked: int = 0
    canceled: int = 0


class AgentCapabilities(BaseModel):
    kind: str = "cli"
    resources: list[str] = Field(default_factory=list)
    max_concurrency: int = 1
    quota: dict[str, Any] = Field(default_factory=dict)
    auth: dict[str, Any] = Field(default_factory=dict)


class AgentSnapshot(BaseModel):
    config_hash: str
    model: str | None = None
    reasoning_effort: str | None = None
    capabilities: AgentCapabilities = Field(default_factory=AgentCapabilities)


class JobManifest(BaseModel):
    inputs_version: int | None = None
    task_resources: dict[str, list[str]] = Field(default_factory=dict)
    framework_version: str
    service_version: str
    suite_id: str
    suite_hash: str
    dataset: str | None = None
    tasks: dict[str, str] = Field(default_factory=dict)
    agents: dict[str, AgentSnapshot] = Field(default_factory=dict)
    config_hash: str
    created_at: str


class Job(BaseModel):
    id: str
    state: JobState
    suite: str
    dataset: str | None = None
    agents: list[str]
    seeds: list[int]
    repeats: int
    priority: int
    note: str
    idempotency_key: str | None = None
    total_runs: int
    counts: JobCounts
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    manifest: JobManifest | None = None


class Run(BaseModel):
    id: str
    job_id: str
    task_id: str
    agent: str
    seed: int
    repeat_index: int
    dataset: str | None = None
    state: RunState
    run_dir: str | None = None
    score: float | None = None
    outcome: str | None = None
    error_class: str | None = None
    attempts: int = 0
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    heartbeat_at: str | None = None


class Event(BaseModel):
    id: int
    job_id: str | None = None
    run_id: str | None = None
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class JobResponse(BaseModel):
    job: Job
    created: bool


class CatalogSuite(BaseModel):
    id: str
    description: str = ""
    tasks: list[str]
    path: str


class CatalogAgent(BaseModel):
    id: str
    name: str
    model: str | None = None
    controllable: bool = True
    capabilities: AgentCapabilities = Field(default_factory=AgentCapabilities)


class CatalogTask(BaseModel):
    id: str
    title: str
    category: str = ""
    axis: str = ""
    time_limit_seconds: int = 0
    resources: list[str] = Field(default_factory=list)


class AgentState(BaseModel):
    agent: str
    state: str = "ready"  # ready | quota_blocked | auth_blocked | cooldown
    blocked_until: str | None = None
    reason: str | None = None
    error_class: str | None = None
    updated_at: str


class Catalog(BaseModel):
    suites: list[CatalogSuite]
    agents: list[CatalogAgent]
    tasks: list[CatalogTask] = Field(default_factory=list)


class JobProgress(BaseModel):
    job_id: str
    state: JobState
    total: int
    queued: int
    running: int
    scored: int
    failed: int
    blocked: int
    canceled: int
    percent: float
    terminal: bool
    started_at: str | None = None
    elapsed_seconds: float = 0.0
    by_agent: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_task: dict[str, dict[str, Any]] = Field(default_factory=dict)
    recent: list[dict[str, Any]] = Field(default_factory=list)


class CalibrationTrack(BaseModel):
    total: int = 0
    labeled: int = 0
    in_progress: int = 0


class CalibrationSummary(BaseModel):
    total: int = 0
    labeled: int = 0
    in_progress: int = 0
    by_track: dict[str, CalibrationTrack] = Field(default_factory=dict)
    url: str = ""


class CompatibilityRequest(BaseModel):
    job_ids: list[str] = Field(min_length=2)
    require_same_agent_configs: bool = False


class CompatibilityResult(BaseModel):
    comparable: bool
    reasons: list[str] = Field(default_factory=list)
    jobs: list[dict[str, Any]] = Field(default_factory=list)
