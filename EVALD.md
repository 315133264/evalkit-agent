# EVALD：评估服务化路线

目标：把 `evalkit` 从“命令行脚本”升级成常驻评估服务。AI Agent 通过 MCP/Skill 提交任务、查询状态、读取报告；服务负责排队、调度、执行、验收、judge 和阶段性结果。服务不主动推送，Agent 定时轮询。

## 总体架构

```text
Skill / MCP client / Chat
          │
      evald API (FastAPI)
          │
   Job DB (SQLite) ── Scheduler
          │                │
      Event bus        Worker pool
          │                │
   Notifier / dashboard  evalkit runners
          │                │
      User sync        artifacts + reports
```

`evalkit` 仍是执行引擎；`evald` 只做控制面，不重写 verifier/judge/report。

## 模块

| 模块 | 职责 |
|---|---|
| `evald.models` | Job/Run/Event 状态、请求/响应模型 |
| `evald.db` | SQLite schema、连接、迁移 |
| `evald.service` | 提交、取消、重试、查询、状态推进 |
| `evald.inputs` | 保存提交时选中的题包和候选配置，按 manifest 校验执行输入 |
| `evald.api` | FastAPI REST 接口 |
| `evald.worker` | 领取 queued run，调用 evalkit，完成 verify/judge/scorecard |
| `evald.scheduler` | 资源锁、配额窗口、重试/续跑 |
| `evald.catalog` | suite/agent/task 目录与版本 |
| `evald.mcp_server` | MCP tools/resources/subscriptions |
| `evald.progress` | 阶段性结果、计数、按 Agent/任务、最近完成 |
| `evald.dashboard` | 可选 Web 面板；复用人工校准页 |

## 通用性约束（必须）

`evald` 核心代码里**不允许出现任何 Agent 名称**。Agent 差异只通过配置和能力声明表达。

### 1. Agent capabilities

`configs/agents.json` 每个 Agent 可声明：

```json
"capabilities": {
  "kind": "cli|desktop|webhook|manual",
  "resources": ["desktop", "network"],
  "max_concurrency": 1,
  "quota": {"mode": "window", "cooldown_seconds": 18000},
  "auth": {"requires_login": true}
}
```

- `resources` 决定调度锁：`desktop`、`perf`、`network`、`gpu`
- `quota` 决定退避窗口，不在代码里判断“是不是 Kimi”
- `max_concurrency` 决定同一 Agent 的并发
- `kind` 只用于资源/能力推断，不用于业务分支

### 2. 通用错误策略

`evald/errors.py` + `configs/error_policy.json`：

| code | 状态 | error_class | 行为 |
|---|---|---|---|
| `quota` | blocked | `blocked_quota` | 冷却后重试 |
| `auth` | blocked | `blocked_auth` | 需要重新登录/人工处理 |
| `network` | blocked | `blocked_network` | 短暂退避 |
| `timeout` | scored | — | 标准结果，不重试 |
| `evaluator` | failed | `invalid_evaluator` | 框架错误，不记能力失败 |
| `crash` | failed | `agent_crash` | 可重试 |
| `service` | blocked | `service_unavailable` | 短暂退避 |

规则只匹配 `outcome` 和适配器提供的 `start_error` 文本，不匹配 Agent 名字。  
如果某个 Agent 有特殊错误措辞，把它加到 `configs/error_policy.json` 的 patterns，而不是改 worker。

### 3. 适配器契约

所有 Agent adapter 必须输出统一的 `run-record.json`：

- `outcome`
- `task_score`
- `agent_result.start_error`
- `agent_result.exit_code` / `timed_out`

Worker 只读这些标准字段。Agent 特有的登录/配额/桌面/网络问题，由 adapter 转成标准错误文本和 outcome。

### 4. 测试约束

`tests/test_evald_errors.py::test_no_agent_names_in_evald` 会扫描 `evald/*.py`，禁止出现 Agent 名称。

## 分阶段与验收

### Step 1：服务核心（已完成）

已落地：

- `evald/` 包：config / models / db / service / api / cli
- SQLite schema：jobs / runs / events / meta
- Job/Run 状态机
- `POST /api/jobs`、`GET /api/jobs`、`GET /api/jobs/{id}`、`GET /api/jobs/{id}/runs`
- `POST /api/jobs/{id}/cancel`
- `GET /api/runs`、`GET /api/runs/{id}`、`POST /api/runs/{id}/retry`
- `GET /api/catalog`、`GET /api/health`、`GET /api/events`
- 幂等提交、参数校验、冲突处理、事件记录
- CLI：`evald serve / init-db / submit / status / runs / catalog / cancel`
- 18 个 evald 测试（service + API），全套 83 个测试通过

启动：

```bash
python3 -m evald serve --config configs/service.json
# http://127.0.0.1:8780/docs
```

验收：不启动任何 Agent，也能创建/查询/取消/重试 job；`evalkit validate` 38 任务 / 28 suite 通过，`doctor` ready。

### Step 2：Worker 执行（已完成）

已落地：

- `evald.worker`：原子领取 queued run、执行、写回状态
- Worker 从作业的输入快照读取题包和候选配置，调用 `evalkit run --repeat-index N` 执行队列指定的一次重复。N 从 1 开始，对应服务端的 `repeat_index + 1`。
- 完成后 `verify → judge → scorecard`（可按配置关闭）
- 通用错误策略：`service_error` 按 quota/auth/network/service 分类为 `blocked`，`invalid_evaluator` → `failed`，`timeout` 按标准结果记分
- 每次领取使用独立目录 `runs-service/<job_id>/<run_id>/attempt-<attempts>/`，其中包含子进程日志 `worker.log` 和本次执行生成的评测目录。成功记录的 `run_dir` 指向含 `run-record.json` 的目录。
- CLI：`evald worker --once / --drain / --loop`
- 9 个 worker 测试；Step 3 后全套 111 个测试通过
- 集成验证：dryrun + D3 跑通 `queued → running → verifying → scored`，job 变为 `completed`
- scorecard 后处理验证通过

每个 Worker 进程串行领取，多个进程共享 SQLite 队列。

### Step 3：调度与资源锁（已完成）

已落地：

- `agent_state` 表：`ready / quota_blocked / auth_blocked / cooldown`
- 通用资源锁：`perf`、`desktop`、`network`、`gpu`，容量来自 `configs/service.json`
- claim 时检查：
  - Agent `max_concurrency`
  - Agent `capabilities.resources`
  - 任务 `resources` + `axis/category=performance` → `perf`
  - `agent_state` 配额/认证阻塞
- `BEGIN IMMEDIATE` 原子领取，多 worker 不会重复拿同一 run
- quota/auth/network/service 阻塞写入 Agent 状态，成功 run 自动清除
- 每次领取时 `attempts` 加一，首次领取为 1。手动重试和超时回收只负责重新入队。旧数据库沿用已有编号。
- Worker 默认每 30 秒按本次编号更新心跳，持续到验收、Judge、scorecard 和最终写回结束。状态、结果、对应事件和候选配额状态在同一事务中提交。
- `evald recover` 将心跳超时的 `running`、`verifying`、`judging` 记录重新入队，清除上一轮结果引用。回收和取消立即撤销该次写回资格。已启动的子进程可能继续写本次目录，迟到的 Worker 返回 `attempt_lost`，数据库以有效领取的结果为准。
- 升级时一并重启现有 Worker，确保所有写入方都携带本次编号。
- API：
  - `GET /api/agents/state`
  - `POST /api/agents/{agent}/clear`
  - `POST /api/runs/recover?stale_seconds=600`
- CLI：`evald recover --stale-seconds 600`
- 6 个 scheduler 测试 + 2 个 recovery 测试；46 个 evald 测试，111 个总测试通过

### Step 4：Catalog 与版本（已完成）

已落地：

- `JobManifest` 快照：
  - framework / service version
  - suite id + suite hash
  - dataset
  - 每个 task 的 `task_hash`
  - 每个 Agent 的 config hash / model / effort / capabilities
  - 全局 config hash（agents + scheduler）
- 提交 job 时写入 `var/manifests/<job_id>.json`
- 新作业在入队前把所选题包和候选配置复制到数据库同级的 `manifests/inputs/<job_id>/`。同一作业的候选、种子、重复执行和重试共享这份副本。服务优先读取 `worker.agent_config`，省略时使用 `agents_config`。题面、数据集素材、rubric 和自定义评分器使用题包内的相对路径。
- `inputs_version=1` 的作业按 manifest 中的候选能力与任务资源领取。Worker 在执行前校验题包和候选配置的哈希。`run-record.json` 的 `artifacts.task_pack` 指向快照，`frozen_inputs` 记录两个哈希。复验、重算和 Judge 均按这条记录加载题包和数据集，哈希不符时报告错误。
- 旧版作业继续按原路径执行。Judge 的模型与启动命令使用 Worker 的 `judge_config`，评审材料来自当前 run 的快照与产物。
- 闭卷运行会遮盖快照库和默认备份目录。使用 `root-hide` 的候选会临时改变这些目录的宿主机权限，同一账号的并发提交或验收可能受影响。使用自定义备份目录时，将它加入闭卷路径配置。
- API：
  - `GET /api/jobs/{id}/manifest`
  - `POST /api/compatibility`
- CLI：
  - `evald manifest --job <id>`
  - `evald compat --jobs <id1,id2> [--require-same-agent-configs]`
- 可比性规则：
  - framework version 相同
  - suite 相同
  - dataset 相同
  - task hashes 完全一致
  - 可选要求 Agent config hash 相同
- 测试：manifest 快照、同 suite 可比、不同 suite/dataset 不可比、task 文件变更后 hash 不一致、API 兼容性
- 50 个 evald 测试，115 个总测试通过

### 按作业生成汇总与分级

```bash
python3 -m evald report --jobs JOB_ID --out reports/service --config configs/service.json
```

`--jobs` 接受一个作业 ID 或用逗号分隔的多个 ID。多作业汇总校验 manifest 的框架版本、suite、数据集与题包哈希。同一候选在多个作业中出现时，其配置哈希也须一致。

- `summary.json` 和 `summary.md` 展示作业完成情况、每个候选的计划数与实际样本数。服务从同一份 SQLite 快照读取所有计划 run，每条已结算的 run 读取数据库登记的 `run_dir/run-record.json`。记录缺失或与数据库不符时，命令给出对应的 run ID。
- 每条有数值成绩的已结算 run 计一个样本，零分也计入。重试共用原 run ID。独立提交的两条 run 即使种子相同，也各计一次。排队、运行、失败、阻塞、取消和等待人工评分都体现在完成情况里。
- `tiers.json` 和 `tiers.md` 使用同一批样本，每项检查列出通过数、实际样本数和计划数。该题所有计划样本都达到门槛，才满足这项检查。已有样本未达标记为未通过，已有样本均达标但尚有缺口记为证据不足。确认更高档位还需满足前置档位。
- 独立运行及 V1 存档仍可使用 `evalkit report --runs` 和 `evalkit tiers --runs`。目录分级使用同一题、同一数据集的全部实际样本。历史目录混有多个数据集时，每题沿用最近一次运行所属的数据集。

### Step 5：MCP + Skill（已完成）

已落地：

- 无外部 SDK 依赖的 MCP stdio server：`evald/mcp_server.py`
- `evald mcp --config configs/service.json`
- Tools：
  - `eval_submit_suite`
  - `eval_get_job`
  - `eval_wait_job`
  - `eval_list_jobs`
  - `eval_list_runs`
  - `eval_get_report`
  - `eval_compatibility`
  - `eval_catalog`
  - `eval_agent_states`
  - `eval_clear_agent`
  - `eval_cancel_job`
  - `eval_retry_run`
  - `eval_recover_runs`
- Resources：
  - `eval://catalog`
  - `eval://agents/state`
  - `eval://jobs/{id}`
  - `eval://jobs/{id}/runs`
  - `eval://jobs/{id}/manifest`
- 不提供 push 订阅；job/run 状态通过 `eval_get_progress` 主动轮询
- Skill：`skills/evald/SKILL.md`
- 测试：JSON-RPC 单元测试 + 真实 stdio 子进程 roundtrip
- 57 个 evald 测试，122 个总测试通过

### Step 6：阶段性结果与轮询（已完成）

- 不做主动通知、日报、周报、push subscription
- `GET /api/jobs/{id}/progress`：计数、百分比、按 Agent/任务、最近结果、耗时
- `GET /api/progress`：所有 active job 的阶段性结果
- MCP：`eval_get_progress`，支持单 job 或 active jobs
- Resource：`eval://jobs/{id}/progress`
- Agent/Skill 负责定时轮询并把阶段性结果同步给用户
- 测试：progress service/API/MCP
- 59 个 evald 测试，124 个总测试通过

### Step 7：Dashboard 与人工校准（已完成）

- `GET /dashboard`：evald 服务面板
  - 总览：active jobs、total/scored/running/queued/failed/blocked
  - Jobs 表：状态、进度条、scored、失败/阻塞、创建时间
  - 点击 job 查看：按 Agent/任务统计、最近结果、manifest、取消
  - Agent 状态表：quota/auth/cooldown，支持 clear
  - 人工校准卡：已评/总数、code/media 进度、跳转校准页
- `GET /api/calibration/summary`：读取 calibration manifest/labels
- 页面每 5 秒主动刷新；仍然没有 push
- 测试：dashboard HTML、calibration summary、job detail API
- 61 个 evald 测试，126 个总测试通过

### Step 8a：本地数据生命周期（已完成）

- `evald backup`
  - SQLite backup API：`var/evald.db`
  - `var/manifests/`，含各作业的输入快照。恢复已生成的运行记录时，快照应放回记录引用的位置。
  - `reports/v1/calibration/labels/`
  - `configs/agents.json`
  - 输出 `var/backups/<timestamp>/backup.json`
- `evald prune`
  - 默认 dry-run，报告可释放空间
  - `--keep-days` / `--keep-jobs`
  - 只清理 `workspace/`、`logs/`、`node_modules/`、`dist/`、`*-home` 等可重产目录
  - 永远保留 run-record / score / verification / judge / scorecard / manifest
  - `--purge-output` 可选清理 output
- `evald doctor`
  - DB integrity、jobs/runs、缺失 run 目录、孤儿 job 目录
  - manifests、calibration labels、磁盘/日志大小
- `evald stats`
  - 缓存 60 秒的存储统计，供 Dashboard 使用
- 日志
  - `var/logs/evald.log`
  - RotatingFileHandler，按大小轮转
  - token / Authorization / api_key / secret 脱敏
- Dashboard
  - 新增 run disk、disk free、artifact warnings
- 测试：备份、dry-run、实际清理、孤儿/缺失检测、日志脱敏、storage API
- 67 个 evald 测试，132 个总测试通过

### Step 8b：远程安全（不适用）

当前是本地单用户、`127.0.0.1`、MCP stdio，不启用 auth/TLS/RBAC/审计。只有未来远程暴露或多用户时才需要。

## 设计约束

- AI Agent 不直接跑 shell；所有动作走 API/MCP。
- MCP tool 立即返回 job_id，不长时间阻塞。
- verifier 是唯一真值；judge/人工只做质量旁证。
- 性能题串行；ZCode 桌面独占；Kimi 按窗口调度。
- `blocked_quota` / `blocked_auth` 不是能力失败。
- 任务版本/config 版本不一致时，不允许直接比较结果。
