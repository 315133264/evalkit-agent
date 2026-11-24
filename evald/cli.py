"""CLI for the evald service."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from .api import create_app
from .config import ServiceConfig
from .models import JobCreate
from .logging import setup_logging
from .maintenance import backup, doctor_report, prune, storage_stats
from .mcp_server import McpServer
from .report import write_job_report
from .service import EvaldError, EvaldService
from .worker import Worker, WorkerConfig


def _config(args) -> ServiceConfig:
    return ServiceConfig.from_file(args.config)


def _print(value) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _cmd_serve(args) -> int:
    import uvicorn

    config = _config(args)
    setup_logging(config)
    app = create_app(config)
    host = args.host or config.host
    port = args.port or config.port
    print(f"evald listening on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level=args.log_level)
    return 0


def _cmd_init_db(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    _print({"ok": True, "db": str(service.config.db_path)})
    return 0


def _cmd_submit(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    agents = [item.strip() for item in args.agents.split(",") if item.strip()]
    seeds = [int(item.strip()) for item in args.seeds.split(",") if item.strip()]
    payload = JobCreate(
        suite=args.suite,
        agents=agents,
        seeds=seeds,
        dataset=args.dataset,
        repeats=args.repeats,
        priority=args.priority,
        note=args.note,
        idempotency_key=args.idempotency_key,
    )
    job, created = service.submit_job(payload)
    _print({"job": job.model_dump(mode="json"), "created": created})
    return 0


def _cmd_status(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    if args.job:
        _print(service.get_job(args.job).model_dump(mode="json"))
    else:
        _print([job.model_dump(mode="json") for job in service.list_jobs(state=args.state, limit=args.limit)])
    return 0


def _cmd_progress(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    if args.job:
        _print(service.get_job_progress(args.job, recent_limit=args.recent_limit).model_dump(mode="json"))
    else:
        _print([item.model_dump(mode="json") for item in service.active_job_progress(limit=args.limit)])
    return 0


def _cmd_runs(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    runs = service.list_runs(job_id=args.job, state=args.state, agent=args.agent, task=args.task, limit=args.limit)
    _print([run.model_dump(mode="json") for run in runs])
    return 0


def _cmd_mcp(args) -> int:
    config = _config(args)
    setup_logging(config, console=False)
    service = EvaldService(config)
    service.init()
    McpServer(service).serve_stdio()
    return 0


def _cmd_worker(args) -> int:
    config = _config(args)
    setup_logging(config)
    service = EvaldService(config)
    service.init()
    worker_config = WorkerConfig.from_service(service.config)
    if args.poll_interval is not None:
        worker_config = replace(worker_config, poll_interval=args.poll_interval)
    if args.max_runs is not None:
        worker_config = replace(worker_config, max_runs=args.max_runs)
    worker = Worker(service, worker_config, worker_id=args.worker_id)
    if args.once:
        result = worker.run_once()
        _print(result.as_dict() if result else {"result": None})
        return 0
    if args.loop:
        worker.run_forever()
        return 0
    results = worker.run_drain()
    _print([result.as_dict() for result in results])
    return 0


def _cmd_recover(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    recovered = service.recover_stale_runs(stale_seconds=args.stale_seconds)
    _print({"recovered": recovered, "count": len(recovered)})
    return 0


def _cmd_backup(args) -> int:
    config = _config(args)
    setup_logging(config, console=False)
    _print(backup(config, out_dir=args.out))
    return 0


def _cmd_prune(args) -> int:
    config = _config(args)
    setup_logging(config, console=False)
    _print(
        prune(
            config,
            keep_days=args.keep_days,
            keep_jobs=args.keep_jobs,
            dry_run=not args.apply,
            purge_output=args.purge_output,
        )
    )
    return 0


def _cmd_doctor(args) -> int:
    config = _config(args)
    setup_logging(config, console=False)
    report = doctor_report(config)
    _print(report)
    return 0 if report.get("ok") else 1


def _cmd_stats(args) -> int:
    config = _config(args)
    setup_logging(config, console=False)
    _print(storage_stats(config, max_age=args.max_age))
    return 0


def _cmd_manifest(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    job = service.get_job(args.job)
    if not job.manifest:
        print(json.dumps({"error": "manifest missing"}, ensure_ascii=False))
        return 1
    _print(job.manifest.model_dump(mode="json"))
    return 0


def _cmd_compat(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    job_ids = [item.strip() for item in args.jobs.split(",") if item.strip()]
    result = service.check_compatibility(
        job_ids, require_same_agent_configs=args.require_same_agent_configs
    )
    _print(result.model_dump(mode="json"))
    return 0


def _cmd_report(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    job_ids = [job_id.strip() for job_id in args.jobs.split(",") if job_id.strip()]
    try:
        cohort = write_job_report(service, job_ids, args.out)
    except (EvaldError, OSError, ValueError) as exc:
        print(f"report failed: {exc}", file=sys.stderr)
        return 1
    _print({"out": str(args.out), **cohort})
    return 0


def _cmd_catalog(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    _print(service.catalog().model_dump(mode="json"))
    return 0


def _cmd_cancel(args) -> int:
    service = EvaldService(_config(args))
    service.init()
    _print(service.cancel_job(args.job).model_dump(mode="json"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evald", description="Evaluation control plane for evalkit")
    parser.add_argument("--config", default="configs/service.json", help="service config path")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="service config path")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", parents=[common], help="run the HTTP API")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--log-level", default="info")
    serve.set_defaults(func=_cmd_serve)

    init_db = sub.add_parser("init-db", parents=[common], help="create the SQLite schema")
    init_db.set_defaults(func=_cmd_init_db)

    submit = sub.add_parser("submit", parents=[common], help="submit a campaign")
    submit.add_argument("--suite", required=True)
    submit.add_argument("--agents", required=True, help="comma-separated agent ids")
    submit.add_argument("--seeds", default="42", help="comma-separated seeds")
    submit.add_argument("--dataset", default=None)
    submit.add_argument("--repeats", type=int, default=1)
    submit.add_argument("--priority", type=int, default=0)
    submit.add_argument("--note", default="")
    submit.add_argument("--idempotency-key", default=None)
    submit.set_defaults(func=_cmd_submit)

    status = sub.add_parser("status", parents=[common], help="show jobs or one job")
    status.add_argument("--job", default=None)
    status.add_argument("--state", default=None)
    status.add_argument("--limit", type=int, default=100)
    status.set_defaults(func=_cmd_status)

    progress = sub.add_parser("progress", parents=[common], help="show staged job progress")
    progress.add_argument("--job", default=None)
    progress.add_argument("--recent-limit", type=int, default=20)
    progress.add_argument("--limit", type=int, default=50)
    progress.set_defaults(func=_cmd_progress)

    runs = sub.add_parser("runs", parents=[common], help="list runs")
    runs.add_argument("--job", default=None)
    runs.add_argument("--state", default=None)
    runs.add_argument("--agent", default=None)
    runs.add_argument("--task", default=None)
    runs.add_argument("--limit", type=int, default=500)
    runs.set_defaults(func=_cmd_runs)

    mcp = sub.add_parser("mcp", parents=[common], help="run the MCP stdio server")
    mcp.set_defaults(func=_cmd_mcp)

    worker = sub.add_parser("worker", parents=[common], help="execute queued runs")
    mode = worker.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="run one queued run")
    mode.add_argument("--drain", action="store_true", help="run until the queue is empty")
    mode.add_argument("--loop", action="store_true", help="keep polling forever")
    worker.add_argument("--poll-interval", type=float, default=None)
    worker.add_argument("--max-runs", type=int, default=None)
    worker.add_argument("--worker-id", default="worker")
    worker.set_defaults(func=_cmd_worker)

    recover = sub.add_parser("recover", parents=[common], help="requeue stale running runs")
    recover.add_argument("--stale-seconds", type=int, default=600)
    recover.set_defaults(func=_cmd_recover)

    backup_parser = sub.add_parser("backup", parents=[common], help="backup DB, manifests and calibration labels")
    backup_parser.add_argument("--out", default=None)
    backup_parser.set_defaults(func=_cmd_backup)

    prune_parser = sub.add_parser("prune", parents=[common], help="prune disposable run artifacts")
    prune_parser.add_argument("--keep-days", type=int, default=None)
    prune_parser.add_argument("--keep-jobs", type=int, default=None)
    prune_parser.add_argument("--dry-run", action="store_true", help="report reclaimable space without deleting (default)")
    prune_parser.add_argument("--apply", action="store_true", help="actually delete disposable artifacts")
    prune_parser.add_argument("--purge-output", action="store_true")
    prune_parser.set_defaults(func=_cmd_prune)

    doctor_parser = sub.add_parser("doctor", parents=[common], help="check DB, artifacts, disk and logs")
    doctor_parser.set_defaults(func=_cmd_doctor)

    stats_parser = sub.add_parser("stats", parents=[common], help="show storage stats")
    stats_parser.add_argument("--max-age", type=float, default=60.0)
    stats_parser.set_defaults(func=_cmd_stats)

    manifest = sub.add_parser("manifest", parents=[common], help="show a job manifest snapshot")
    manifest.add_argument("--job", required=True)
    manifest.set_defaults(func=_cmd_manifest)

    compat = sub.add_parser("compat", parents=[common], help="check whether jobs are comparable")
    compat.add_argument("--jobs", required=True, help="comma-separated job ids")
    compat.add_argument("--require-same-agent-configs", action="store_true")
    compat.set_defaults(func=_cmd_compat)

    report = sub.add_parser("report", parents=[common], help="write a summary and tiers for selected jobs")
    report.add_argument("--jobs", required=True, help="comma-separated job ids")
    report.add_argument("--out", required=True, type=Path, help="directory for the JSON and Markdown reports")
    report.set_defaults(func=_cmd_report)

    catalog = sub.add_parser("catalog", parents=[common], help="show suites, agents and tasks")
    catalog.set_defaults(func=_cmd_catalog)

    cancel = sub.add_parser("cancel", parents=[common], help="cancel a job")
    cancel.add_argument("--job", required=True)
    cancel.set_defaults(func=_cmd_cancel)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
