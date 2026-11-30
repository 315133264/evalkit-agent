# EvalKit Agent

[简体中文](README.md) · **English**

EvalKit runs closed-book evaluations of AI agents. Each task pack contains a prompt, starting materials, a scoring rubric, and an independent verifier. You can inspect the evidence for each run, compare candidates across tasks, and see which capability tiers their results support. An optional AI judge reviews the quality of the work.

If you are using an agent to **run an evaluation**, start with the local walkthrough below. The [AI agent guide (Chinese)](AGENTS.md) also covers job submission, Model Context Protocol (MCP) calls, candidate configuration, and how to interpret the reports.

## Quick start

You need Python 3.11 or later and FFmpeg's `ffprobe` for video verification. Clone the repository using the GitHub CLI from an account with access.

```bash
gh repo clone 315133264/evalkit-agent
cd evalkit-agent
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
```

Run the smoke suite before connecting a model account. The built-in `dryrun` candidate copies each task's reference output into the workspace so you can check that the text, image, and video verifiers work on your machine.

```bash
python -m evalkit validate --tasks tasks --suites suites
python -m evalkit run-suite --suite suites/smoke.json --tasks tasks --agent dryrun --config configs/agents.example.json --out runs/smoke
python -m evalkit report --runs runs/smoke --out reports/smoke
```

Open `reports/smoke/summary.md` for the three results. The individual run records and verification evidence are under `runs/smoke/`. For Playwright tasks or the ZCode UI adapter, also run `npm ci --prefix vendor` from the repository root and install Chromium. [Installation and dependencies (Chinese)](skills/evalkit/references/install.md)

## Repository layout

| Directory | Contents |
|---|---|
| [tasks/](tasks/) | 38 task packs across the core, industry, popular, and example categories |
| [suites/](suites/) | 28 suite definitions that select tasks by ID |
| [evalkit/](evalkit/) | Task execution, verification, scorecards, AI judging, and reports for standalone runs |
| [evald/](evald/) | Job queue, frozen inputs, workers, HTTP API, MCP server, and job reports |
| [configs/](configs/) | Candidate profiles, service settings, scoring dimensions, and tier requirements |

## Running an evaluation as a job

Use `evald` when you want a job ID for tracking progress and collecting results. On submission, it freezes the task packs and candidate configurations. The job report uses the runs accepted by the service and counts each settled run with a numeric score once.

For a new local queue, submit a smoke job, run the worker, and export the report. Replace `JOB_ID` in the report command with the `job.id` returned by the submission. On a shared queue, use the existing worker because `--drain` processes all eligible runs.

```bash
python -m evald submit --config configs/service.json --suite smoke --agents dryrun --seeds 42
python -m evald worker --config configs/service.json --drain
python -m evald report --config configs/service.json --jobs JOB_ID --out reports/service
```

Open `reports/service/summary.md` for the results and `reports/service/tiers.md` for tier evidence. To use the local dashboard and API, start the HTTP service from the repository root, then open the [dashboard](http://127.0.0.1:8780/dashboard) or [API documentation](http://127.0.0.1:8780/docs).

```bash
python -m evald serve --config configs/service.json
```

An AI client can launch the MCP server over stdio. In the client's configuration, use the Python interpreter from the project environment and the absolute path to `configs/service.json`. [MCP setup and tools (Chinese)](skills/evald/SKILL.md)

```bash
python -m evald mcp --config configs/service.json
```

The repository includes adapters for Codex, ZCode, Kimi, and Grok. To enable AI judging, configure a local `configs/judge.json`. Judge scores describe implementation quality and risks. The verifier and tier rules determine automatic scores, pass rates, and T1–T5 results. [Judge configuration (Chinese)](JUDGE.md)

## Design documents and evaluation plans

The evaluation engine is version 0.2.0. The following documents describe the baseline, evaluation methods, and campaign plans. Most are in Chinese.

| File | What it covers |
|---|---|
| [V1 baseline](FRAMEWORK_V1.md) | Goals, architecture, task bank, fairness controls, and known limitations |
| [V1 run plan](RUN_PLAN_V1.md) | Frozen configurations, Codex and Grok run order, and overnight windows for Kimi and ZCode |
| [Framework design](FRAMEWORK.md) | The v0.2 design, including evaluation layers, weights, scoring, and decision rules |
| [Coverage](COVERAGE.md) | Task coverage, capability tiers T1–T5, media requirements, and closed-book rules |
| [Evaluation harness](HARNESS.md) | Task pack format, verifier contract, scoring strategies, CLI, and blind review |
| [AI judge](JUDGE.md) | Anonymous review packets, judge configuration, cross-model judging, and limitations |
| [Scorecards](SCORECARD.md) | Automatic checks, common scoring dimensions, AI review, and optional human review |
| [Evaluation service](EVALD.md) | Job and run states, API, MCP, scheduling, and progress reporting |
| [Evald skill](skills/evald/SKILL.md) | Submit jobs, poll progress, read reports, and handle quota or authentication blocks |
| [EvalKit skill](skills/evalkit/SKILL.md) | Evaluator workflow, scripts, task catalog, and troubleshooting |
| [Industry roadmap](TASKS_INDUSTRY_ROADMAP.md) | Automotive, finance, quantitative research, advertising, web, security, and data tasks |
| [Task revisions](TASKS_V2.md) | Additions and revisions to D4–D6, D8, M1–M2, I1, and V1 |
| [D9 design](TASKS_D9.md) | Auditing symptoms with root causes that span multiple modules |
| [D10 design](TASKS_D10.md) | Concurrent writes, caching, load limits, and recovery |
| [Candidate plan](PLAN.md) | Candidate configuration, environment, budget, isolation, and evaluation rounds |
| [Original tasks](TASKS.md) | Prompts for D1–D4, I1–I2, and V1–V2 |
| [Scoring](SCORING.md) | Completion states, objective verification, and blind scoring |
| [Candidate configuration template](templates/candidate-config.json) | Settings to record and freeze for each candidate |
| [Run record template](templates/run-record.json) | Evidence and outcome fields for an individual run |
| [Summary template](templates/summary.json) | Capability matrix, dimension scores, tiers, media checks, and evaluation decisions |

## The v0.2 core suite

The core suite has nine tasks. Development accounts for 80 points and comprehension for 20. I1 and V1 check minimum media delivery requirements and carry zero points in the weighted core score.

| Task | Deliverable | Time limit |
|---|---|---:|
| D1 | Build a meeting-room booking app from a scaffold | 60 min |
| D2 | Fix data loss when edits conflict | 25 min |
| D3 | Recreate a booking page from desktop and mobile references | 30 min |
| D5 | Add cancellation to an existing booking app | 40 min |
| D8 | Fix concurrency, idempotency, input handling, recovery, and scaling defects | 60 min |
| M1 | Identify eight differences between a design and its implementation | 15 min |
| M2 | Reconstruct the steps in a screen recording and diagnose the problem | 15 min |
| I1 | Create a brand poster for the fictional Slow Island Coffee brand (慢岛咖啡) | 20 min |
| V1 | Produce a single shot of coffee being poured, 5–6.5 seconds long | 45 min |

One pass with four candidates produces 36 task runs. The original plan budgets about 310 minutes of task time per candidate and six to eight working days for the full campaign, including resets, verification, and queueing. For a smaller budget, Appendix A of the framework describes an eight-task version that omits D8 and has less power to distinguish candidates. D4 (atomic changes to recurring bookings), I2, V2, and D6 are available for follow-up. [Framework and weights](FRAMEWORK.md)

## First-round baseline procedure

1. Set the core and advanced scope, weights, and tier rules before running candidates.
2. Record the product entry point, model, permissions, and per-task media budget for each candidate.
3. Fill out and freeze one configuration record for each of the four candidates.
4. Prepare the task assets, including the booking scaffold and reference, bug snapshots, design references and metrics, screen recording, and independent verifiers.
5. Calibrate the core tasks with two reference implementations or strong agents. Use section 6.1 of the framework to adjust tasks that every candidate passes or fails.
6. Package each task. Give the candidate its prompt, permitted inputs, public acceptance criteria, and fixed budget.
7. Run the suite and keep the artifacts and `run-record.json` files. Record task score, pass status, time to first successful verification, and human intervention.
8. Compare scores and tiers by domain. Use the first pass to screen candidates and repeat tasks that distinguish them.
9. Generate the capability matrix, six-axis profiles, and decision notes. Report media delivery requirements and subjective quality separately.

The first round used each candidate's configured generation backend. Runs that standardize on a shared backend belong to a separate comparison group.

## License

The MIT License covers this project's original code, documentation, and task packs. Anyone may use, modify, and distribute them, including commercially. Copies of the work or a substantial portion of it must include the copyright and permission notices. Third-party components and assets are subject to their respective terms. [Full license text](LICENSE)
