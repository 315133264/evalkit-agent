from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from .adapters import ARANA_DEFAULT_COMMAND, AgentConfigError, capture_version, load_agents, restore_closed_book, webhook_ping
from .archive import archive_paths
from .loader import TaskValidationError, find_task, list_task_paths, load_task, validate_suites, validate_tasks
from .report import load_records, write_report
from .judge import judge_report, run_judge, write_judge_packet
from .review import apply_review, init_review
from .scorecard import write_scorecard
from .runner import RunOptions, rescore_run, run_suite, run_task, verify_run
from .scoring import ScoringError
from .tiers import write_tiers
from .util import read_json, run_process, write_json
from .verifier import VerificationError


DEFAULT_CONFIG = Path("configs/agents.example.json")
DEFAULT_TASKS = Path("tasks")
DEFAULT_RUNS = Path("runs")
DEFAULT_REPORTS = Path("reports")
DEFAULT_TIERS = Path("configs/tiers.json")


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_list(args: argparse.Namespace) -> int:
    rows = []
    for path in list_task_paths(Path(args.tasks)):
        try:
            task = load_task(path)
            rows.append((task.id, task.category, task.axis, task.points, task.time_limit_seconds, task.title, str(path)))
        except TaskValidationError as exc:
            rows.append(("INVALID", "-", "-", "-", "-", str(path), "; ".join(exc.errors)))
    if not rows:
        print("no tasks found")
        return 1
    for row in rows:
        print(f"{row[0]:<24} {row[1]:<12} {row[2]:<12} {str(row[3]):>5} {str(row[4]):>6}s  {row[5]}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    results = validate_tasks(Path(args.tasks))
    if not results:
        print("no tasks found")
        return 1
    failed = 0
    for path, errors in results:
        if errors:
            failed += 1
            print(f"FAIL {path}")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"OK   {path}")
    print(f"\n{len(results) - failed} passed, {failed} failed")
    if getattr(args, "suites", None):
        suite_results = validate_suites(Path(args.suites), Path(args.tasks))
        suite_failed = 0
        for path, errors in suite_results:
            if errors:
                suite_failed += 1
                print(f"FAIL {path}")
                for error in errors:
                    print(f"  - {error}")
            else:
                print(f"OK   {path}")
        print(f"suites: {len(suite_results) - suite_failed} passed, {suite_failed} failed")
        failed += suite_failed
    return 1 if failed else 0


def cmd_run(args: argparse.Namespace) -> int:
    task_path = Path(args.task)
    if not task_path.exists():
        task_path = find_task(Path(args.tasks), args.task)
    if args.repeat_index is None:
        repeat_count = args.repeat if args.repeat is not None else load_task(task_path).repeats
        repeat_indices = range(1, max(1, repeat_count) + 1)
    else:
        if args.repeat_index < 1:
            raise ValueError("--repeat-index must be at least 1")
        repeat_indices = (args.repeat_index,)
    for repeat_index in repeat_indices:
        record = run_task(
            RunOptions(
                task_path=task_path,
                agent_id=args.agent,
                config_path=Path(args.config),
                out_dir=Path(args.out),
                repeat_index=repeat_index,
                no_verify=args.no_verify,
                timeout_override=args.timeout,
                outcome_override=args.outcome,
                assistance=args.assistance,
                notes=args.notes or "",
                prune_workspace=args.prune,
                seed=args.seed,
                dataset=args.dataset,
            )
        )
        print(f"run: {record['run_id']}")
        print(f"outcome: {record['outcome']}  score: {record['task_score']}  pass: {record['task_pass']}")
        print(f"dir: {Path(args.out) / record['run_id']}")
        if record.get("outcome") == "service_error":
            error = (record.get("agent_result") or {}).get("start_error") or record.get("failure_reason")
            print(f"SERVICE ERROR: {error}")
            print("Stopped because the agent service/quota is unavailable.")
            return 2
    return 0


def cmd_run_suite(args: argparse.Namespace) -> int:
    records = run_suite(
        Path(args.suite),
        Path(args.tasks),
        args.agent,
        Path(args.config),
        Path(args.out),
        repeats=args.repeats,
        no_verify=args.no_verify,
        outcome_override=args.outcome,
        prune_workspace=args.prune,
        stop_on_service_error=args.stop_on_service_error,
        seed=args.seed,
        dataset=args.dataset,
    )
    for record in records:
        print(f"{record['run_id']}: {record['outcome']} score={record['task_score']} pass={record['task_pass']}")
    if records and records[-1].get("outcome") == "service_error":
        error = (records[-1].get("agent_result") or {}).get("start_error") or "agent service unavailable"
        suite = read_json(Path(args.suite))
        completed = {str(record.get("task_id")) for record in records}
        remaining = [str(task) for task in suite.get("tasks", []) if str(task) not in completed]
        print(f"SERVICE ERROR: {error}")
        print("Stopped immediately because the agent service/quota is unavailable.")
        if remaining:
            print("Remaining tasks: " + ", ".join(remaining))
        return 2
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    record = rescore_run(Path(args.run), outcome_override=args.outcome)
    print(f"run: {record.get('run_id')}")
    print(f"outcome: {record.get('outcome')}  score: {record.get('task_score')}  pass: {record.get('task_pass')}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    record = verify_run(Path(args.run), outcome_override=args.outcome)
    print(f"run: {record.get('run_id')}")
    print(f"outcome: {record.get('outcome')}  score: {record.get('task_score')}  pass: {record.get('task_pass')}")
    return 0


def cmd_scorecard(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    human_path = Path(args.human) if args.human else None
    out_dir = Path(args.out) if args.out else None
    catalog_path = Path(args.catalog) if args.catalog else None
    scorecard = write_scorecard(run_dir, human_path=human_path, out_dir=out_dir, catalog_path=catalog_path)
    target = out_dir or run_dir
    print(f"scorecard: {scorecard.get('task_id')} / {scorecard.get('candidate')}")
    print(f"status: {scorecard.get('status')}  recommendation: {scorecard.get('recommendation')}")
    print(f"quality_index: {scorecard.get('quality_index')} ({scorecard.get('quality_source')})")
    print(f"wrote {target / 'scorecard.json'}")
    print(f"wrote {target / 'scorecard.md'}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    records = load_records(Path(args.runs))
    if not records:
        print(f"no run records under {args.runs}")
        return 1
    summary = write_report(records, Path(args.out), title=args.title)
    print(f"wrote {Path(args.out) / 'summary.json'}")
    print(f"wrote {Path(args.out) / 'summary.md'}")
    print(f"candidates: {len(summary.get('candidates', []))}  primary: {(summary.get('decision') or {}).get('primary')}")
    return 0


def cmd_tiers(args: argparse.Namespace) -> int:
    records = load_records(Path(args.runs))
    if not records:
        print(f"no run records under {args.runs}")
        return 1
    result = write_tiers(records, Path(args.config), Path(args.out))
    print(f"wrote {Path(args.out) / 'tiers.json'}")
    print(f"wrote {Path(args.out) / 'tiers.md'}")
    for candidate in result.get("candidates", []):
        print(
            f"{candidate.get('candidate')}: confirmed={candidate.get('highest_confirmed') or '—'} "
            f"provisional={candidate.get('highest_provisional') or '—'}"
        )
    return 0


def cmd_review_init(args: argparse.Namespace) -> int:
    sheet = init_review(Path(args.run))
    print(f"wrote {Path(args.run) / 'review-sheet.json'}")
    print(f"artifacts: {len(sheet.get('artifacts', []))}  manual checks: {len(sheet.get('checks', []))}")
    return 0


def cmd_review_apply(args: argparse.Namespace) -> int:
    record = apply_review(Path(args.run), Path(args.scores))
    print(f"outcome: {record.get('outcome')}  score: {record.get('task_score')}  pass: {record.get('task_pass')}")
    return 0


def cmd_judge_init(args: argparse.Namespace) -> int:
    packet = write_judge_packet(Path(args.run))
    print(f"wrote {Path(args.run) / 'judge-packet.json'}")
    print(f"wrote {Path(args.run) / 'judge-prompt.md'}")
    print(f"profile: {packet.get('profile')}  dimensions: {len(packet.get('dimensions', []))}")
    return 0


def cmd_judge_run(args: argparse.Namespace) -> int:
    result = run_judge(Path(args.run), Path(args.config))
    overall = (result.get("scores") or {}).get("overall") or {}
    print(f"judge: {result['meta'].get('judge')}  overall: {overall.get('score')}  confidence: {overall.get('confidence')}")
    print(f"wrote {Path(args.run) / 'judge-scores.json'}")
    print(f"wrote {Path(args.run) / 'judge-review.md'}")
    return 0


def cmd_judge_report(args: argparse.Namespace) -> int:
    result = judge_report(Path(args.runs), Path(args.out))
    print(f"rows: {len(result.get('rows', []))}")
    print(f"wrote {Path(args.out) / 'summary.md'}")
    print(f"wrote {Path(args.out) / 'summary.json'}")
    return 0


def cmd_init_task(args: argparse.Namespace) -> int:
    template = Path(args.template)
    target = Path(args.out)
    if target.exists() and not args.force:
        print(f"target exists: {target} (use --force)")
        return 1
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(template, target)
    task_json = target / "task.json"
    spec = read_json(task_json)
    spec["id"] = args.id
    spec["title"] = args.title or args.id
    spec["category"] = args.category
    spec["axis"] = args.axis or ("understanding" if args.category == "understanding" else ("media" if args.category in ("image", "video") else "delivery"))
    spec["points"] = args.points
    spec["time_limit_seconds"] = args.time_limit
    spec["repeats"] = max(1, args.repeats)
    write_json(task_json, spec)
    (target / "prompt.md").write_text(
        f"# {args.title or args.id}\n\n在这里写可直接发给被测 agent 的题面。\n",
        encoding="utf-8",
    )
    print(f"created {target}")
    print("next: edit task.json / prompt.md / rubric.json / verify/verify.py")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    root = Path(__file__).resolve().parent.parent
    print(root / "schemas" / "task.schema.json")
    print(root / "schemas" / "verification.schema.json")
    return 0


def cmd_webhook_check(args: argparse.Namespace) -> int:
    agents = load_agents(Path(args.config))
    agent = agents.get(args.agent)
    if not agent:
        print(f"agent not found: {args.agent}")
        return 2
    if agent.builtin != "webhook":
        print(f"agent {args.agent} is not a webhook agent (builtin={agent.builtin})")
        return 2
    result = webhook_ping(agent, args.message)
    print(f"status: {result.get('status')}  elapsed: {result.get('elapsed_seconds')}s")
    if result.get("error"):
        print(f"error: {result['error']}")
    body = str(result.get("body") or "")
    print(body[:4000])
    return 0 if 200 <= int(result.get("status") or 0) < 300 else 1


def cmd_arana_check(args: argparse.Namespace) -> int:
    agents = load_agents(Path(args.config))
    agent = agents.get(args.agent)
    if not agent:
        print(f"agent not found: {args.agent}")
        return 2
    if agent.builtin != "arana":
        print(f"agent {args.agent} is not an arana agent (builtin={agent.builtin})")
        return 2
    configured = (agent.arana or {}).get("command") or ARANA_DEFAULT_COMMAND
    command = [configured] if isinstance(configured, str) else list(configured)
    command.extend(["send", "--json", "--timeout", str(args.timeout), args.message])
    tunnel = (agent.arana or {}).get("tunnel")
    if tunnel:
        command.extend(["--tunnel", str(tunnel)])
    result = run_process(command, cwd=Path.cwd(), env=agent.env, timeout=args.timeout + 180)
    stdout = result.get("stdout", "").strip()
    stderr = result.get("stderr", "").strip()
    if stderr:
        print(stderr[-2000:], file=sys.stderr)
    print(stdout[:6000])
    if result.get("timed_out"):
        print("arana check timed out", file=sys.stderr)
        return 3
    return 0 if result.get("exit_code") == 0 else 1


def cmd_arana_restore(args: argparse.Namespace) -> int:
    try:
        errors = restore_closed_book(Path(args.state))
    except Exception as exc:  # noqa: BLE001
        print(f"restore failed: {exc}", file=sys.stderr)
        return 2
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"restored: {args.state}")
    return 0


def cmd_archive(args: argparse.Namespace) -> int:
    manifest = archive_paths([Path(path) for path in args.paths], Path(args.out), copy=args.copy)
    destination = Path(args.out) / str(manifest["archived_at"])
    for entry in manifest["entries"]:
        print(f"{entry['status']:<8} {entry['source']} -> {entry.get('target', '')}")
    print(f"archive: {destination}")
    return 0


def cmd_isolation_check(args: argparse.Namespace) -> int:
    import shutil as _shutil

    agents = load_agents(Path(args.config))
    failed = False
    for agent_id, agent in agents.items():
        mode = agent.isolation.get("mode") or ("root-hide" if agent.builtin in ("arana", "zcode-ui") else "none")
        if mode == "bwrap" and not _shutil.which("bwrap"):
            print(f"FAIL {agent_id}: bwrap requested but not installed")
            failed = True
        elif mode == "root-hide":
            print(f"WARN {agent_id}: root-hide is not a hard sandbox; use a dedicated user/container/VM for strict isolation")
        elif mode == "none":
            print(f"WARN {agent_id}: no isolation; closed-book cannot be guaranteed")
        else:
            print(f"OK   {agent_id}: isolation={mode} isolated_home={bool(agent.isolation.get('isolated_home', False))}")
    return 1 if failed else 0


def cmd_doctor(args: argparse.Namespace) -> int:
    import shutil as _shutil

    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, ok, detail))

    for command in ("python3", "node", "npm", "bwrap", "ffmpeg", "ffprobe", "google-chrome"):
        path = _shutil.which(command)
        check(command, bool(path), path or "not found")
    cloudflared = _shutil.which("cloudflared")
    check("cloudflared", bool(cloudflared), cloudflared or "optional, needed for Grok/Arana")
    for container in ("docker", "podman"):
        path = _shutil.which(container)
        check(container, bool(path), path or "optional, recommended for GUI-agent isolation")
    playwright = Path("vendor/node_modules/playwright-core")
    check("playwright-core", playwright.exists(), str(playwright))
    tasks = validate_tasks(Path(args.tasks))
    invalid = [path for path, errors in tasks if errors]
    check("tasks", not invalid, f"{len(tasks) - len(invalid)}/{len(tasks)} valid")
    suite_path = Path(getattr(args, "suites", "suites"))
    if suite_path.is_dir():
        suites = validate_suites(suite_path, Path(args.tasks))
        invalid_suites = [path for path, errors in suites if errors]
        check("suites", not invalid_suites, f"{len(suites) - len(invalid_suites)}/{len(suites)} valid")
    else:
        check("suites", True, "optional directory not found")
    config = Path(args.config)
    check("agent config", config.is_file(), str(config))
    for agent_id, ok, detail in checks:
        print(f"{'OK  ' if ok else 'MISS'} {agent_id:<16} {detail}")
    critical = {"python3", "node", "npm", "tasks", "agent config"}
    failed = [name for name, ok, _ in checks if not ok and name in critical]
    if failed:
        print("critical missing: " + ", ".join(failed))
        return 1
    print("doctor: ready (warnings above are optional)")
    return 0


def cmd_config_check(args: argparse.Namespace) -> int:
    agents = load_agents(Path(args.config))
    for agent_id, agent in agents.items():
        model = agent.model or "default"
        effort = agent.reasoning_effort or "default"
        isolation_mode = agent.isolation.get("mode") or "none"
        if agent.builtin:
            print(f"{agent_id:<16} builtin={agent.builtin} model={model} effort={effort} controllable={agent.model_controllable} isolation={isolation_mode}")
            continue
        version = capture_version(agent)
        status = "ok" if version.get("exit_code") == 0 else "check"
        text = version.get("stdout") or version.get("stderr") or ""
        first = text.splitlines()[0] if text else "(no version command)"
        print(f"{agent_id:<16} {status:<5} {first}  model={model} effort={effort} controllable={agent.model_controllable} isolation={isolation_mode}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evalkit", description="Pluggable agent evaluation harness")
    parser.add_argument("--version", action="version", version=f"evalkit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="list task packs")
    p.add_argument("--tasks", default=str(DEFAULT_TASKS))
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("validate", help="validate task packs and optional suites")
    p.add_argument("--tasks", default=str(DEFAULT_TASKS))
    p.add_argument("--suites", default=None)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("run", help="run one task")
    p.add_argument("--task", required=True, help="task directory or task id")
    p.add_argument("--tasks", default=str(DEFAULT_TASKS), help="task root used when --task is an id")
    p.add_argument("--agent", required=True)
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--out", default=str(DEFAULT_RUNS))
    repetition = p.add_mutually_exclusive_group()
    repetition.add_argument("--repeat", type=int, help="default: task.json repeats (1)")
    repetition.add_argument("--repeat-index", type=int, help="execute only this one-based repeat")
    p.add_argument("--timeout", type=float, default=None, help="override agent timeout in seconds")
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("--outcome", default=None, help="override outcome, e.g. access_blocked")
    p.add_argument("--prune", action="store_true", help="delete node_modules/dist after scoring")
    p.add_argument("--assistance", default="none", choices=["none", "approval_only", "technical_hint", "takeover"])
    p.add_argument("--notes", default=None)
    p.add_argument("--seed", type=int, default=None, help="randomization seed (also EVALKIT_SEED)")
    p.add_argument("--dataset", default=None, help="named dataset variant from task.json datasets")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("run-suite", help="run all tasks in a suite")
    p.add_argument("--suite", required=True)
    p.add_argument("--tasks", default=str(DEFAULT_TASKS))
    p.add_argument("--agent", required=True)
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--out", default=str(DEFAULT_RUNS))
    p.add_argument("--repeats", type=int, default=None)
    p.add_argument("--no-verify", action="store_true")
    p.add_argument("--outcome", default=None)
    p.add_argument("--prune", action="store_true")
    p.add_argument("--seed", type=int, default=None, help="randomization seed (also EVALKIT_SEED)")
    p.add_argument("--dataset", default=None, help="named dataset variant from task.json datasets")
    p.add_argument(
        "--continue-on-service-error",
        action="store_false",
        dest="stop_on_service_error",
        default=True,
        help="do not stop the suite on quota/auth/service errors",
    )
    p.set_defaults(func=cmd_run_suite)

    p = sub.add_parser("score", help="re-score one run from verification.json")
    p.add_argument("--run", required=True)
    p.add_argument("--outcome", default=None)
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("verify", help="run verification on an existing manual run, then score")
    p.add_argument("--run", required=True)
    p.add_argument("--outcome", default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("scorecard", help="build a hard-metric + AI/human dimension scorecard")
    p.add_argument("--run", required=True)
    p.add_argument("--human", default=None, help="optional human review JSON")
    p.add_argument("--out", default=None, help="output directory (default: run directory)")
    p.add_argument("--catalog", default=None, help="dimensions catalog (default: configs/dimensions.json)")
    p.set_defaults(func=cmd_scorecard)

    p = sub.add_parser("tiers", help="evaluate the T1-T5 capability ladder")
    p.add_argument("--runs", default=str(DEFAULT_RUNS))
    p.add_argument("--config", default=str(DEFAULT_TIERS))
    p.add_argument("--out", default=str(DEFAULT_REPORTS / "tiers"))
    p.set_defaults(func=cmd_tiers)

    p = sub.add_parser("report", help="aggregate run records")
    p.add_argument("--runs", default=str(DEFAULT_RUNS))
    p.add_argument("--out", default=str(DEFAULT_REPORTS))
    p.add_argument("--title", default="Agent 评测汇总")
    p.set_defaults(func=cmd_report)

    review = sub.add_parser("review", help="manual/blind review")
    review_sub = review.add_subparsers(dest="review_command", required=True)
    p = review_sub.add_parser("init", help="create review sheet")
    p.add_argument("--run", required=True)
    p.set_defaults(func=cmd_review_init)
    p = review_sub.add_parser("apply", help="apply review scores and re-score")
    p.add_argument("--run", required=True)
    p.add_argument("--scores", required=True)
    p.set_defaults(func=cmd_review_apply)

    judge = sub.add_parser("judge", help="AI/LLM judge for run artifacts")
    judge_sub = judge.add_subparsers(dest="judge_command", required=True)
    p = judge_sub.add_parser("init", help="build anonymized judge packet and prompt")
    p.add_argument("--run", required=True)
    p.set_defaults(func=cmd_judge_init)
    p = judge_sub.add_parser("run", help="run a configured judge agent")
    p.add_argument("--run", required=True)
    p.add_argument("--config", default="configs/judge.example.json")
    p.set_defaults(func=cmd_judge_run)
    p = judge_sub.add_parser("report", help="aggregate judge scores")
    p.add_argument("--runs", default=str(DEFAULT_RUNS))
    p.add_argument("--out", default=str(DEFAULT_REPORTS / "ai-review"))
    p.set_defaults(func=cmd_judge_report)

    p = sub.add_parser("init-task", help="scaffold a task pack from the template")
    p.add_argument("--id", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--title", default=None)
    p.add_argument("--category", default="development", choices=["development", "understanding", "image", "video", "generic"])
    p.add_argument("--axis", default=None)
    p.add_argument("--points", type=float, default=10)
    p.add_argument("--time-limit", type=int, default=900)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--template", default=str(DEFAULT_TASKS / "_template"))
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init_task)

    p = sub.add_parser("schema", help="print schema paths")
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("webhook-check", help="send a test message to a webhook agent")
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--agent", required=True)
    p.add_argument("--message", default="请回复 OK")
    p.set_defaults(func=cmd_webhook_check)

    p = sub.add_parser("arana-check", help="send a test message through the Arana bridge")
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--agent", required=True)
    p.add_argument("--message", default="请只回复 OK")
    p.add_argument("--timeout", type=int, default=180)
    p.set_defaults(func=cmd_arana_check)

    p = sub.add_parser("arana-restore", help="restore paths hidden for a closed-book Arana run")
    p.add_argument("--state", required=True)
    p.set_defaults(func=cmd_arana_restore)

    p = sub.add_parser("doctor", help="check harness dependencies and task/config validity")
    p.add_argument("--tasks", default=str(DEFAULT_TASKS))
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--suites", default="suites")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("archive", help="move old runs/reports/artifacts into a hidden archive")
    p.add_argument("paths", nargs="+")
    p.add_argument("--out", default="archives")
    p.add_argument("--copy", action="store_true")
    p.set_defaults(func=cmd_archive)

    p = sub.add_parser("isolation-check", help="inspect agent isolation modes and residual risks")
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.set_defaults(func=cmd_isolation_check)

    p = sub.add_parser("config-check", help="print agent version / command status")
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.set_defaults(func=cmd_config_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (TaskValidationError, AgentConfigError, ScoringError, VerificationError, FileNotFoundError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
