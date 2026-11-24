"""FastAPI surface for evald."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Query, Response
from fastapi.responses import FileResponse, JSONResponse

from .config import ServiceConfig
from .maintenance import storage_stats
from .models import (
    AgentState,
    CalibrationSummary,
    Catalog,
    CompatibilityRequest,
    CompatibilityResult,
    Event,
    Job,
    JobCreate,
    JobManifest,
    JobProgress,
    JobResponse,
    Run,
)
from .service import (
    ConflictError,
    EvaldService,
    EvaldValidationError,
    NotFoundError,
)


DASHBOARD = Path(__file__).with_name("dashboard.html")


def create_app(config: ServiceConfig) -> FastAPI:
    service = EvaldService(config)
    service.init()

    app = FastAPI(
        title="evald",
        version="0.1.0",
        description="Evaluation control plane for evalkit.",
    )
    app.state.service = service
    app.state.config = config

    @app.exception_handler(NotFoundError)
    async def not_found(_request, exc: NotFoundError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def conflict(_request, exc: ConflictError):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(EvaldValidationError)
    async def invalid(_request, exc: EvaldValidationError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/dashboard")
    def dashboard():
        if not DASHBOARD.is_file():
            return JSONResponse(status_code=500, content={"detail": "dashboard.html missing"})
        return FileResponse(DASHBOARD, media_type="text/html")

    @app.get("/api/storage")
    def storage():
        return storage_stats(config, max_age=60.0)

    @app.get("/api/calibration/summary", response_model=CalibrationSummary)
    def calibration_summary():
        return service.calibration_summary()

    @app.get("/api/health")
    def health():
        return service.health()

    @app.get("/api/catalog", response_model=Catalog)
    def catalog():
        return service.catalog()

    @app.post("/api/jobs", response_model=JobResponse, status_code=201)
    def submit_job(payload: JobCreate, response: Response):
        job, created = service.submit_job(payload)
        response.status_code = 201 if created else 200
        response.headers["X-Idempotent"] = "false" if created else "true"
        return JobResponse(job=job, created=created)

    @app.get("/api/jobs", response_model=list[Job])
    def list_jobs(
        state: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        return service.list_jobs(state=state, limit=limit)

    @app.get("/api/jobs/{job_id}", response_model=Job)
    def get_job(job_id: str):
        return service.get_job(job_id)

    @app.get("/api/jobs/{job_id}/progress", response_model=JobProgress)
    def get_progress(job_id: str, recent_limit: int = Query(default=20, ge=1, le=500)):
        return service.get_job_progress(job_id, recent_limit=recent_limit)

    @app.get("/api/progress", response_model=list[JobProgress])
    def active_progress(limit: int = Query(default=50, ge=1, le=500)):
        return service.active_job_progress(limit=limit)

    @app.get("/api/jobs/{job_id}/manifest", response_model=JobManifest)
    def get_manifest(job_id: str):
        job = service.get_job(job_id)
        if not job.manifest:
            raise NotFoundError(f"job has no manifest: {job_id}")
        return job.manifest

    @app.post("/api/compatibility", response_model=CompatibilityResult)
    def compatibility(payload: CompatibilityRequest):
        return service.check_compatibility(
            payload.job_ids,
            require_same_agent_configs=payload.require_same_agent_configs,
        )

    @app.get("/api/jobs/{job_id}/runs", response_model=list[Run])
    def list_job_runs(
        job_id: str,
        state: str | None = Query(default=None),
        agent: str | None = Query(default=None),
        task: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=5000),
    ):
        service.get_job(job_id)
        return service.list_runs(job_id=job_id, state=state, agent=agent, task=task, limit=limit)

    @app.post("/api/jobs/{job_id}/cancel", response_model=Job)
    def cancel_job(job_id: str):
        return service.cancel_job(job_id)

    @app.get("/api/runs", response_model=list[Run])
    def list_runs(
        job_id: str | None = Query(default=None),
        state: str | None = Query(default=None),
        agent: str | None = Query(default=None),
        task: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=5000),
    ):
        return service.list_runs(job_id=job_id, state=state, agent=agent, task=task, limit=limit)

    @app.post("/api/runs/recover")
    def recover_runs(stale_seconds: int = Query(default=600, ge=30, le=86400)):
        recovered = service.recover_stale_runs(stale_seconds=stale_seconds)
        return {"recovered": recovered, "count": len(recovered)}

    @app.get("/api/runs/{run_id}", response_model=Run)
    def get_run(run_id: str):
        return service.get_run(run_id)

    @app.post("/api/runs/{run_id}/retry", response_model=Run)
    def retry_run(run_id: str):
        return service.retry_run(run_id)

    @app.get("/api/agents/state", response_model=list[AgentState])
    def agent_states():
        return service.agent_states()

    @app.post("/api/agents/{agent}/clear", response_model=AgentState)
    def clear_agent(agent: str):
        return service.clear_agent(agent)

    @app.get("/api/events", response_model=list[Event])
    def list_events(
        job_id: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=5000),
    ):
        return service.list_events(job_id=job_id, limit=limit)

    @app.get("/")
    def root():
        return {
            "service": "evald",
            "version": "0.1.0",
            "docs": "/docs",
            "health": "/api/health",
        }

    return app
