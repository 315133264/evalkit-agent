# evalkit 评测引擎

一个可插拔的 Agent 评测框架：题目、验收脚本、评分规则都放在任务包里，引擎本身不绑定具体题目。开发、图像、视频、性能四类任务用同一套流程加载。

## 1. 设计目标

| 目标 | 实现 |
|---|---|
| 题目可插拔 | 每个任务是一个目录，含 `task.json`、`prompt.md`、`rubric.json`、`verify/` |
| 验收独立 | 验收脚本单独运行，不读 agent 自写测试作为结论 |
| 评分可扩展 | `weighted`、`count`、`f1`、`media`、`custom` 五种策略 |
| 结果可追溯 | 每次运行保存题面、日志、工作区、验收 JSON、评分 JSON、run-record |
| 媒体可盲评 | `review init` 生成匿名评审表，`review apply` 回写并重算 |
| 汇总可配置 | 按 `category`、`axis`、`points` 自动生成矩阵、维度分和档位 |

## 2. 目录

```
evalkit/                 # 引擎代码
tasks/
  _template/             # 新任务模板
  examples/
    dev-smoke/           # 开发类冒烟任务
    image-smoke/         # 图像类冒烟任务
    video-smoke/         # 视频类冒烟任务
configs/agents.example.json
suites/smoke.json
schemas/task.schema.json
schemas/verification.schema.json
tests/
HARNESS.md
```

### 2.1 流程

```
任务包 / suite
  → 加载与校验
  → 创建 run 目录，复制 fixtures
  → setup（可选）
  → 调用 agent（限时、捕获日志）
  → 运行验证命令（独立于 agent）
  → 评分策略（weighted/count/f1/media/custom）
  → 可选人工/盲评（review init → apply）
  → run-record.json
  → report → summary.json / summary.md
```

## 3. 快速开始

```bash
# 1. 校验所有任务包
python3 -m evalkit validate --tasks tasks

# 2. 用 dryrun 跑一个开发冒烟任务（复制 solution/ 到工作区）
python3 -m evalkit run \
  --task tasks/examples/dev-smoke \
  --agent dryrun \
  --config configs/agents.example.json \
  --out runs

# 3. 跑整套冒烟任务
python3 -m evalkit run-suite \
  --suite suites/smoke.json \
  --tasks tasks \
  --agent dryrun \
  --config configs/agents.example.json \
  --out runs

# 4. 汇总
python3 -m evalkit report --runs runs --out reports
```

输出：

```
runs/<run_id>/
  run-record.json       # 单次运行记录（对齐 templates/run-record.json）
  verification.json     # 验收脚本原始结果
  score.json            # 评分明细
  prompt.md             # 实际发给 agent 的题面
  workspace/            # agent 工作区
  output/               # 验收脚本输出
  logs/                 # agent / verifier / setup 日志
reports/
  summary.json          # 矩阵、维度分、档位、决策
  summary.md            # 人读报告
```

批量运行时，`workspace/` 会包含 `node_modules`，容易占满磁盘。加 `--prune` 可在评分后删除 `node_modules`、`dist`、`.vite`，并清理 Codex 运行时的 `codex-home/{cache,plugins,log,sessions}` 与 `history.jsonl`，保留源码、日志和产物：

```bash
python3 -m evalkit run-suite ... --prune
```

### 3.1 随机种子

需要随机化数据集、fixture 或验收参数时，用 `--seed` 固定随机源：

```bash
python3 -m evalkit run --task my-task --agent codex --seed 42 ...
python3 -m evalkit run-suite --suite suites/core.json --agent codex --seed 42 ...
```

- 也可用环境变量 `EVALKIT_SEED=42`；命令行 `--seed` 优先。
- 引擎把 seed 写入 `run-record.json` 的 `seed` 字段。
- agent 进程环境会收到 `EVALKIT_SEED`（bwrap 沙盒通过 `--setenv` 传入）。
- 验收命令环境同样收到 `EVALKIT_SEED`，可用于生成/选择数据集。
- seed 只负责可复现；任务包需要在 setup 或 verifier 中显式读取 `EVALKIT_SEED` 才会真正随机化。
- 同一个 seed + 同一任务包 + 同一 agent 应得到同分布的数据集，但 agent 行为本身仍可能不确定。

### 3.2 多数据集变体

任务包可以在 `task.json` 里定义 `datasets`，同一套验收逻辑下切换 fixture、题面、分值和 setup：

```json
{
  "datasets": {
    "easy": { "fixtures_dir": "fixtures-easy" },
    "hard": {
      "fixtures_dir": "fixtures-hard",
      "prompt_file": "prompt-hard.md",
      "points": 30,
      "title": "X5 缓存优化（hard）",
      "setup": [["python3", "seed_data.py"]]
    }
  }
}
```

选择方式：

```bash
python3 -m evalkit run --task x5-cache-opt --dataset hard ...
python3 -m evalkit run-suite --suite suites/industry.json --dataset hard ...
```

- 也支持环境变量 `EVALKIT_DATASET=hard`；命令行 `--dataset` 优先。
- 数据集名为 `default` 时，不传 `--dataset` 会自动使用它。
- 允许覆盖：`title`、`description`、`points`、`time_limit_seconds`、`fixtures_dir`、`prompt_file`、`setup`、`metadata`；`verification`、`rubric`、`scoring` 共用，避免变体偷偷放宽验收。
- 引擎把数据集名写入 `run-record.json` 的 `dataset`，并作为 `EVALKIT_DATASET` 传给 setup、agent 和 verifier。
- 报告按 `task@dataset` 分组，所以同一任务的不同变体不会混在一起求平均。
- 变体目录和题面必须存在，`validate` 会检查。
- `run-suite --dataset NAME` 要求套件内所有任务都定义了该数据集，否则在第一个不支持的任务处报错；只给单题加变体时用 `run --dataset`。

### 3.3 Hard 数据集套件

已为 13 个高难度任务提供 `hard` 变体：

| 任务 | hard 增量 |
|---|---|
| X1 精准修复 | 50 并发混合请求体、取消后重试、5,000 条历史订单、3 个相关 BUG |
| X2 开放诊断 | 三项高风险修复全做、8 个诊断问题、5 个方向 |
| X3 日报性能 | 40k 订单/120k 明细、p95 ≤250ms、查询 ≤20、创建后日报新鲜 |
| X4 架构 | 8 个问题/5 个方向、两个结构性信号、迁移/风险说明 |
| WEB1 Feed | 同秒时间戳、删除 cursor、严格 canonical cursor、20 路并发 |
| FIN1 对账 | UTC/上海跨日边界、状态/币种/金额差异、ledger 重复和 gateway-only 重复 |
| SEC1 审计 | 新增导出路径遍历、pickle 反序列化、笔记 IDOR、调试密钥泄露；8 问题/6 类/3 PoC |
| X5 缓存 | 200,000 商品、16 路热读、40 路冷读、非法 name/price 校验 |
| D8 生产加固 | 8 路同槽/幂等并发、5,000 行列表、3 组注入 payload、相邻/重叠边界 |
| D10 性能稳定 | 300 并发写、200 路缓存击穿、500 次命中、1,000 搜索上限 128、4MB 请求体、跨进程 room/search 缓存一致性 |
| D9 复杂审计 | 8 路幂等、重复取消、两次改名、limit=1 分页、admin 权限、多注入 |
| D11 订单一致性 | 多商品原子预占、重复支付、8/20 并发取消、40 路并发创建 |
| D12 导入性能 | 200k 导入、1000+1 原子回滚、limit=1 分页、8 路幂等、4x5000 并发导入 |

运行：

```bash
python3 -m evalkit run-suite --suite suites/hard.json --tasks tasks \
  --agent codex --config configs/agents.json --out runs/codex-hard \
  --dataset hard --prune
```

hard 变体使用独立 `prompt-hard.md`；需要独立参考实现时放 `solution-hard/`，dryrun 会优先复制它。报告按 `task@hard` 分组，可与 base 结果并排比较。

## 4. 任务包

### 4.1 最小结构

```
my-task/
  task.json
  prompt.md
  rubric.json
  verify/verify.py
  fixtures/             # 可选，复制到 workspace
  solution/             # 仅 dryrun 使用
  solution-<dataset>/   # 可选；dryrun 选择该数据集时优先使用
  scoring.py            # 可选，自定义评分
```

### 4.2 task.json

```json
{
  "schema_version": "0.1",
  "id": "d1-booking",
  "version": "0.1",
  "category": "development",
  "axis": "delivery",
  "title": "会议室预约应用",
  "time_limit_seconds": 2700,
  "repeats": 1,
  "models": { "zcode": "GLM-5.3" },
  "reasoning_effort": { "zcode": "max" },
  "points": 21,
  "media_floor": false,
  "scored_only": false,
  "prompt_file": "prompt.md",
  "fixtures_dir": "fixtures",
  "datasets": {
    "hard": { "fixtures_dir": "fixtures-hard", "prompt_file": "prompt-hard.md", "points": 30 }
  },
  "setup": [],
  "verification": {
    "mode": "command",
    "commands": [
      {
        "name": "build",
        "command": ["npm", "ci"],
        "cwd": "workspace",
        "timeout_seconds": 300
      },
      {
        "name": "acceptance",
        "command": ["python3", "verify/verify.py", "--workspace", "{workspace}", "--output", "{output}/verification.json"],
        "cwd": "task",
        "timeout_seconds": 600,
        "result_file": "{output}/verification.json"
      }
    ]
  },
  "scoring": {
    "strategy": "weighted",
    "rubric_file": "rubric.json",
    "pass_rule": "all_required"
  },
  "media": {}
}
```

字段说明：

| 字段 | 说明 |
|---|---|
| `category` | `development`、`understanding`、`image`、`video`、`performance`、`generic` |
| `axis` | 报告画像轴：`delivery`、`repair`、`visual`、`maintenance`、`robustness`、`understanding`、`media`、`performance`、`custom` |
| `repeats` | 该题重复运行次数，默认 1；suite 显式 `repeats` 时以 suite 为准 |
| `models` | 任务级模型覆盖：`{agent_id: model}`；只对 `model_controllable=true` 的 agent 生效 |
| `reasoning_effort` | 任务级思考深度覆盖：`{agent_id: effort}`；同样只对可控 agent 生效 |
| `points` | 计入核心分的分值；媒体底线题填 0 |
| `media_floor` | 参与媒体底线判定；I1/V1 设为 true |
| `scored_only` | 纯计分题，不产生 `task_pass`（例如 D8） |
| `setup` | agent 开始前执行的命令；失败会标记 `invalid_evaluator` |
| `verification.commands` | 验收命令；每条可写 `result_file` 或从 stdout 读 JSON |

### 4.3 题面

`prompt.md` 是直接发给 agent 的文本。支持占位符：

- `{{workspace}}`
- `{{task_id}}`
- `{{time_limit}}`
- `{{run_id}}`

运行时会同时写一份到 `workspace/PROMPT.md`。

### 4.4 rubric.json

```json
{
  "items": [
    {"id": "D1-1", "title": "应用可启动", "required": true, "weight": 1},
    {"id": "D1-2", "title": "SQLite 持久化", "required": true, "weight": 3}
  ]
}
```

- `required: true` 是门槛项；任一失败，`task_pass = false`。
- `weight` 只影响分数，不影响是否通过。
- `id` 与验收脚本输出的 `checks[].id` 对应；也可以用 `verifier_key` 映射。

### 4.5 验收脚本契约

验收脚本应当：

1. 总是退出 0；检查失败用 `passed: false` 表达。
2. 输出一个 JSON 对象：

```json
{
  "checks": [
    {"id": "D1-1", "passed": true, "evidence": "logs/build.txt", "notes": ""}
  ],
  "metrics": {"f1": 0.75, "fixes_fixed": 4},
  "media": {"hard_pass": true, "quality": {"visual_quality": 4}}
}
```

3. 推荐写到 `--output {output}/verification.json`，避免 stdout 混入日志。

可用环境变量：`EVAL_WORKSPACE`、`EVAL_RUN_DIR`、`EVAL_TASK_DIR`、`EVAL_OUTPUT_DIR`。

多个验收命令的结果会合并；`checks[].id` 必须唯一。

### 4.6 suite

一套题用一个 JSON 描述：

```json
{
  "id": "core",
  "description": "核心轮",
  "tasks": ["d1-booking", "d2-bugfix", "d3-visual"],
  "repeats": 1
}
```

```bash
python3 -m evalkit run-suite \
  --suite suites/core.json \
  --tasks tasks \
  --agent codex \
  --config configs/agents.json \
  --out runs
```

`tasks` 只写任务 ID；引擎在 `--tasks` 目录下递归查找。`repeats` 可用 `--repeats` 覆盖。核心/进阶题的任务 ID 与创建顺序见 [suites/PLAN.md](suites/PLAN.md)。

## 5. 评分策略

| 策略 | 公式 / 行为 |
|---|---|
| `weighted` | `100 × Σ(passed × weight) / Σ(weight)` |
| `count` | `100 × 通过项数 / 总项数` |
| `f1` | `metrics.f1 × 100`；没有 f1 时用 precision/recall 计算 |
| `media` | 硬性规格全过 = 通过（100）；否则失败（0）。质量分单独记在 `media.quality_score`，作为人工评注，不改变通过与否 |
| `custom` | 调用任务包里的 `scoring.py` 的 `score(ctx)` |

`pass_rule`：

- `all_required`：所有 required 通过。
- `none`：不产生 `task_pass`（纯计分）。
- `threshold`：`task_score >= threshold`。

### 5.1 自定义评分示例（D8 按修复量计分）

`scoring.py`：

```python
def score(ctx):
    checks = {check["id"]: check for check in ctx["checks"]}
    if not checks.get("D8-7", {}).get("passed"):
        return {"task_score": 0, "task_pass": None, "state": "scored"}
    fixes = sum(
        1 for index in range(1, 7)
        if checks.get(f"D8-{index}", {}).get("passed")
    )
    return {
        "task_score": 10 + 15 * fixes,
        "task_pass": None,
        "state": "scored",
        "metrics": {"fixes_fixed": fixes},
    }
```

`task.json` 中设置：

```json
"scored_only": true,
"scoring": {"strategy": "custom", "custom_scorer": "scoring.py", "pass_rule": "none"}
```

## 6. Agent 配置

`configs/agents.example.json`：

```json
{
  "agents": {
    "dryrun": {
      "builtin": "dryrun"
    },
    "codex": {
      "name": "Codex",
      "command": ["codex", "exec", "--json", "-"],
      "prompt_mode": "stdin",
      "timeout_grace_seconds": 30,
      "model": "actual-model-name",
      "version_command": ["codex", "--version"]
    }
  }
}
```

| 字段 | 说明 |
|---|---|
| `builtin` | `dryrun`：复制 `solution/`（若有 `solution-<dataset>/` 则优先），仅用于冒烟测试 |
| `command` | 非交互命令；支持占位符 `{prompt}`、`{prompt_file}`、`{workspace}`、`{run_dir}`、`{task_id}`、`{run_id}`、`{output}` |
| `prompt_mode` | `arg`（追加为参数）、`stdin`（写入标准输入）、`file`（写 `PROMPT.md` 并传路径）、`none` |
| `timeout_grace_seconds` | 在题面限时之外额外等待的秒数 |
| `version_command` | 记录产品版本，便于配置冻结 |
| `model` | 实际模型名；写入 run-record |
| `track` | `current_configuration` 或自定义组别 |

> 各产品的 CLI 参数不同，`command` 必须按实际产品核对后再冻结。仓库里的 `example-cli` 只是占位示例。

运行前可以先检查命令和版本：

```bash
python3 -m evalkit config-check --config configs/agents.json
```

每次运行会把 `version_command` 的结果写入 run-record 的 `agent_version`，便于发现模型/产品漂移。

### 6.1 没有 CLI 的产品（Web / 云电脑）

Grok Bot 这类产品可能只有 Web 或云电脑入口。用 `builtin: "manual"`：

```json
{
  "agents": {
    "grok-manual": {
      "name": "Grok Bot",
      "builtin": "manual"
    }
  }
}
```

流程：

```bash
# 1. 生成工作区、题面和 MANUAL_RUN.md
python3 -m evalkit run \
  --task tasks/examples/dev-smoke \
  --agent grok-manual \
  --config configs/agents.json \
  --out runs

# 2. 在 Grok Bot 的 Web/云电脑里执行题面
#    把交付物保存到 runs/<run_id>/workspace/

# 3. 运行验收并计分
python3 -m evalkit verify --run runs/<run_id>
```

第一次运行会得到 `awaiting_review`，`task_score` 为空；`verify` 之后才写入分数。人工操作时间需要回填到 `human_actions.active_minutes`。

也可以用 `--no-verify` 跑任何 agent，之后再用 `verify` 补验收。

### 6.1.1 Webhook 产品（Grok Bot）

没有 CLI、但有 HTTP webhook 的产品用 `builtin: "webhook"`：

```json
{
  "name": "Grok Bot (webhook)",
  "builtin": "webhook",
  "webhook": {
    "url_env": "WEBHOOK_URL",
    "key_env": "WEBHOOK_KEY",
    "message_field": "message",
    "timeout_seconds": 600
  }
}
```

发送：

```http
POST <WEBHOOK_URL>
Authorization: Bearer <WEBHOOK_KEY>
Content-Type: application/json

{"message": "<题面>"}
```

返回值处理：

- 纯文本：写入 `workspace/RESPONSE.md`。
- JSON 的 `reply` / `message` / `content` / `text` / `output` / `result`：写入 `RESPONSE.md`。
- JSON 的 `files: [{path, content}]` 或 `content_base64`：写回 `workspace/<path>`，可用于代码/图片/视频交付。
- 非 2xx、超时、连接失败：记为 `service_error`，保留原始响应。

最小调用测试：

```bash
export WEBHOOK_URL='...'
export WEBHOOK_KEY='...'
python3 -m evalkit webhook-check \
  --config configs/agents.json \
  --agent grok-webhook \
  --message "请回复 OK"
```

注意：

- 当前是**同步**适配器；如果 webhook 返回 `task_id` 并需要轮询，要再加 polling 配置/适配。
- webhook 只发 message，不会自动上传 workspace。D1/D2 这类需要项目文件的题，必须确认 Grok 云电脑能访问共享仓库/文件，或用 `grok-manual` 人工把产物放回 workspace。
- 不要把 `WEBHOOK_KEY` 写进仓库；用环境变量。

### 6.1.2 Arana 桥接（Grok Bot）

没有 CLI、但有“任务消息 + 公网回传”桥接的产品用 `builtin: "arana"`。Grok Bot 在本机运行，可以直接读写工作区，也能看图、抽视频帧和生成图片/视频。

```json
{
  "name": "Grok Bot (Arana bridge)",
  "builtin": "arana",
  "arana": {
    "command": ["{user_home}/arana-bridge/arana"],
    "workspace_access": "local",
    "tunnel": "auto",
    "closed_book": {
      "enabled": true,
      "paths": [
        "{project_dir}/tasks",
        "{project_dir}/reports",
        "{project_dir}/.codegraph",
        "{project_dir}/runs-formal",
        "{project_dir}/runs-codex-formal",
        "/tmp/opencode"
      ],
      "hide_run_siblings": "{project_dir}/runs"
    }
  },
  "timeout_grace_seconds": 120
}
```

执行流程：

1. 把题面写入 `workspace/PROMPT.md`，并在本地模式下追加执行环境说明（工作区绝对路径、允许运行命令）。
2. **闭卷隐藏**：把 `tasks/`、`reports/`、`.codegraph/`、`/tmp/opencode` 以及 `runs/` 下除当前 run 以外的目录临时 `chown root:root` + `chmod 700`。原始 uid/gid/mode 写入 `logs/closed-book.json`。
3. 运行 `arana send --json --timeout <limit + grace> -f <PROMPT.md>`。
4. `send` 临时启动本地回传服务和 `cloudflared` 公网隧道，把任务发给 Grok Bot。
5. Grok Bot 直接在本机工作区里读文件、改代码、跑构建/测试、生成媒体。
6. 回传后自动恢复被隐藏的目录；再按普通任务验收、评分、汇总。

本地模式（推荐）：

```json
{"workspace_access": "local"}
```

- 题面只追加工作区路径和“不要修改工作区外文件”的约束。
- 不要求 JSON 文件回传；Grok 直接落盘。
- `result` 文本写入 `RESPONSE.md`，作为过程说明。
- 已验证：D1、D2、D5、D8、D9、D10、M1、M2、I1、V1 都能直接在工作区完成。

远程模式（备用，例如 webhook/云电脑）：

```json
{"workspace_access": "remote", "append_contract": true}
```

远程模式会追加 JSON 交付协议：

```json
{"reply": "文字答案", "files": [{"path": "相对路径", "content": "文本内容"}]}
```

- `reply` 写入 `workspace/RESPONSE.md`。
- `files` 写回 workspace；二进制用 `content_base64`。
- 拒绝绝对路径和 `..`。

闭卷恢复：

```bash
python3 -m evalkit arana-restore --state runs/<run_id>/logs/closed-book.json
```

如果进程被 SIGKILL，自动恢复不会执行，用上面的命令手动恢复。正常结束时 `closed-book.json` 会保留审计记录，`applied` 改为 `false`。

最小检查：

```bash
python3 -m evalkit arana-check --config configs/agents.json \
  --agent grok-arana --message "请只回复 OK" --timeout 150

python3 -m evalkit run --task dev-smoke --agent grok-arana \
  --config configs/agents.json --out runs/smoke --prune
```

正式路径与隔离结论：

- **正式评测统一用 `grok-arana`**，不要用 `grok-bot` 桌面 GUI 跑正式题。Arana 桥接每次 `send` 都是一个独立 webhook job，题目以单条消息下发，回传只包含本次结果。
- 已做污染探针：紧接 `dev-smoke` 之后再发一个 job，询问“上一个评测任务要求创建什么文件、内容是什么”，Grok 回答“不知道”。说明 webhook job 之间没有共享上一题的对话上下文。
- 本地 bwrap 方案已放弃：Grok 的聊天历史来自账号服务端，清空本地 profile 后仍会重新拉取，本地沙盒无法阻断。

限制与注意：

- 闭卷隐藏只覆盖主答案路径（题库、参考答案、旧 run、临时产物）。Grok 与评测进程同一 OS 用户、同一账号，理论上仍可能读到会话日志、shell 历史、应用凭据或用户自己复制的题库副本；严格闭卷应使用独立 Grok 账号 + 独立 OS 用户/容器/VM。
- `tasks/` 在 Grok 执行期间不可读，验收在恢复后运行；不要在同一时间段并行跑需要读题库的其它任务。
- Arana 本地执行依赖 Grok Bot 桌面端在线（`/opt/Grok Bot/grok-bot`），桌面端离线会返回“本机当前未连接”。正式跑之前先确认桌面端和 `arana serve` 正常。
- Arana 桥接有额外延迟。个别任务可用 `evalkit run --timeout <seconds>` 延长单次 agent 时限；`run-record` 会同时保留 `time_limit_seconds` 与 `agent_timeout_seconds`。这类结果必须标注 **extended-time**，不能和标准时限结果直接横向比较。
- 每次 `send` 都会新建临时隧道，通常多花 5–15 秒；批量跑时可以把 `arana serve --tunnel cloudflared` 常驻，复用公网地址。
- 需要本机安装 `cloudflared` 或 `ngrok`。
- 远程任务超时返回 exit 3；需要聊天确认返回 exit 2，评测中按 `needs_input` 失败处理。

### 6.1.3 Kimi Code CLI（闭卷）

Kimi Code 用本机 CLI 的 `-p` 非交互模式：

```json
{
  "name": "Kimi Code (local, closed-book)",
  "command": [
    "{project_dir}/scripts/kimi-closed.sh",
    "{prompt}"
  ],
  "prompt_mode": "arg",
  "isolation": {
    "mode": "bwrap",
    "read_paths": [
      "{user_home}/.kimi-code",
      "{project_dir}/scripts"
    ],
    "env": {
      "HOME": "/home/agent",
      "KIMI_CONFIG_SOURCE": "{user_home}/.kimi-code"
    }
  }
}
```

包装脚本做两件事：

- 从只读挂载的 `~/.kimi-code` 复制 `config.toml`、`credentials/`、`oauth/`、`server.token`、`region`、`device_id` 到沙箱 `HOME`，避免历史会话进入本次运行。
- 执行 `kimi -p "<prompt>" --output-format text`。`-p` 模式下工具调用自动执行，不需要 `-y`（`-y` 与 `-p` 互斥）。

注意：

- 首次使用或 OAuth 过期后，先在真实 HOME 下重新登录 Kimi（CLI 交互或 Kimi 官方入口）；凭据过期会返回 `auth.login_required` 或 `no credential configured`，适配器记 `service_error` 并停止 suite。
- Kimi 的 CLI 使用 5 小时滚动额度；部分套餐还有 7 天（weekly）额度。超出后 stderr 会出现 `5-hour usage limit` 或 `weekly (7-day) usage limit`；适配器会记为 `service_error`，不当作能力失败。
- 模型：`kimi-code/k3.1-pro`（K3.1 Pro），effort 为 `max`。
- 当前重跑：核心 9/9 完成，开发 99.12、理解 83.75、核心 96.05、媒体底线通过，建议码 A。
- 进阶 D4 验收 100 全过，但末尾触发 weekly 限额记 `service_error`；D6/D9/D10/I2/V2/D11-D13 等 weekly 窗口重置后补跑。

### 6.1.4 ZCode 桌面 UI（CDP + bwrap 沙盒）

ZCode 是 Electron 桌面应用。独立 CLI 无法解开桌面端 OS keyring，因此评测用桌面 UI 自动化，并由 **bwrap 每任务启动一个沙盒**：

```bash
scripts/zcode-sandbox-start.sh <workspace> [port]
scripts/zcode-sandbox-stop.sh <sandbox-root>
```

沙盒做三件事：

1. 保留原 HOME/keyring，只把 `.zcode/cli`、`.zcode/v2`、`.zcode/workspace` 和 Electron profile 换成临时目录；`tasks/`、`reports/`、`archives/`、旧 `runs/` 用 tmpfs 隐藏。
2. 把当前 workspace bind 到固定路径 `{user_home}/.zcode-eval-work`，题面只告诉 agent 这个路径。
3. 任务结束停止 app、删除临时目录，原 ZCode 状态不被修改。

适配器配置：

```json
{
  "name": "ZCode (desktop UI, closed-book)",
  "builtin": "zcode-ui",
  "zcode": {
    "cdp_url": "http://127.0.0.1:9222",
    "script": "{project_dir}/scripts/zcode-ui-send.cjs",
    "node_path": "{project_dir}/vendor/node_modules",
    "sandbox": {
      "enabled": true,
      "start_script": "{project_dir}/scripts/zcode-sandbox-start.sh",
      "stop_script": "{project_dir}/scripts/zcode-sandbox-stop.sh",
      "port": 9225,
      "workspace_path": "{user_home}/.zcode-eval-work"
    }
  }
}
```

`zcode-ui-start.sh` 只用于人工/调试，不用于正式评测。

注意：

- 每个任务启动/停止 app 会增加约 15–30 秒；这是隔离成本。
- 沙盒内 keyring 仍使用原用户会话，所以登录态正常；不要改 HOME。
- 任务级 `models.zcode` 仍生效：编码题 `GLM-5.3`，视觉/媒体题 `GLM-5.3-Flash`。
- 配额中断会记 `service_error`，suite 默认停止。
- Grok 正式路径是 Arana webhook job + root-hide；GUI 聊天历史不在 job 上下文中，但账号/OS 用户仍共享。

### 6.1.5 OpenCode CLI（试点）

OpenCode 作为通用命令 agent，用本地包装脚本从 stdin 读 prompt：

```bash
scripts/opencode-run.sh
# opencode run --model deepseek/deepseek-flash --auto --archived --format default "<prompt>"
python3 -m evalkit run --task dev-smoke --agent opencode \
  --config configs/agents.json --out runs/opencode-smoke --prune
```

配置在 `configs/agents.json` 的 `opencode`：

- `model: deepseek/deepseek-flash`
- `isolation.mode: root-hide`
- `closed_book` 隐藏 `tasks/`、`reports/`、`archives/`、`skills/`、`/tmp/opencode`、旧 `runs/` 等
- 通用命令 agent 现在也支持 root-hide；命令结束后自动恢复

注意：root-hide 不是硬沙盒，OpenCode 自己的会话历史/服务仍可访问；严格闭卷需独立 HOME/用户/容器。root-hide 运行期间会临时隐藏 `tasks/`、`reports/`、`runs-v1/`，不要并行改题、写报告或重验；等 agent 调用结束后再操作。

### 6.2 闭卷隔离（bwrap）

`configs/agents.json` 里的 Codex 默认使用 bwrap：只挂载工作区、运行时目录和一份临时 `CODEX_HOME`，不挂载任务包、`solution/`、`verify/` 或历史运行结果。

```json
{
  "isolation": {
    "mode": "bwrap",
    "read_paths": ["{user_home}/.npm-global"],
    "write_paths": ["{user_home}/.cache", "{user_home}/.npm"],
    "codex_home": true,
    "codex_auth": "{user_home}/.codex/auth.json"
  }
}
```

- 工作区会被挂到 `/work/workspace`；prompt 和命令里的 `{workspace}` 会自动替换成这个路径。
- `codex_home` 在沙箱中创建临时 `CODEX_HOME`。设置 `codex_auth` 时，沙箱只读挂载所选认证文件。运行产物不保存这个文件。
- Codex 在外层 bwrap 内需要 `--dangerously-bypass-approvals-and-sandbox`，因为嵌套 user namespace 不可用；隔离边界由外层 bwrap 提供。
- 网络默认保留（模型 API 需要）；如果要做严格出网控制，用容器/代理白名单，而不是 `--unshare-net` 直接断网。
- 没有 bwrap 或没有启用 isolation 时，结果要标注“非闭卷”。

### 6.3 模型与思考深度

Agent 配置支持：

```json
{
  "model": "gpt-6.2-astra",
  "reasoning_effort": "ultra",
  "reasoning_hint": "可选：给不支持显式 effort 的产品的提示词"
}
```

- `model` 为空：不传模型参数，使用产品默认模型（通常是当前可用的最强默认）。
- `model` 有值：Codex/Kimi 通过包装脚本传入；ZCode 在 UI 里选择模型。
- `reasoning_effort`：Codex 通过 `-c model_reasoning_effort=...`；Kimi 改 config 副本的 `default_effort`；ZCode 通过 UI 的思考强度滑杆；Grok 不支持显式设置，会把 `reasoning_hint` 追加到题面。
- 任务级覆盖优先于 agent 配置，例如：
  ```json
  "models": { "zcode": "GLM-5.3" },
  "reasoning_effort": { "zcode": "max" }
  ```
  编码题用 GLM-5.3，图像/视频题用 GLM-5.3-Flash；`model_controllable=false` 的 agent（Grok/manual/webhook）会忽略覆盖，并在 run-record 里记录 `model_override.ignored_reason`。
- 运行记录会写入 `agent_config.model`、`agent_config.reasoning_effort`、`model_override` 和 `sandbox`。模型 ID 无法确认时，应在报告里标 `model_unverified`，不要假装是同一模型。

### 6.4 配额、认证与服务错误

命令型 agent 的 stderr/stdout 出现以下内容会标 `service_error`：

- `provider.rate_limit`、`429 ... usage limit`
- `体验套餐可用额度已用完`、`当前系统繁忙，请更换模型`
- `auth.login_required`、`requires login before`

`run-suite` 默认在遇到第一个 `service_error` 时**立即停止**，打印错误和剩余任务；可用 `--continue-on-service-error` 改为继续。这样不会把配额中断误算成能力分。

### 6.5 隔离模式与交叉污染

| 模式 | 适用 | 隔离边界 |
|---|---|---|
| `bwrap` | Codex、Kimi CLI、ZCode 桌面（每任务沙盒） | 只挂载工作区、运行时和只读配置；推荐 |
| `root-hide` | Grok（Arana webhook job） | 执行期间把题库/旧 run/汇总设为 root-only；停止进程后恢复 |
| `none` | manual/webhook | 非闭卷，只能用于人工流程；结果必须标注 |

`root-hide` 的残留风险：同一 OS 用户、同一产品账号、应用凭据、shell 历史、用户复制的题库副本。Grok 的 Arana 路径已确认 job 之间不共享上一题上下文，但这不等于账号级隔离；严格评测应使用**独立账号 + 独立 OS 用户、容器或 VM**。

### 6.6 归档与隔离检查

```bash
python3 -m evalkit isolation-check --config configs/agents.json
python3 -m evalkit archive runs/old-run runs/old-suite --out archives
```

- `archive` 把旧 run/报告移入 `archives/<timestamp>/`，并写 `manifest.json`；`archives/` 已加入 Grok/ZCode 的 closed-book 隐藏路径。
- `isolation-check` 打印每个 agent 的隔离模式和残留风险；`root-hide` 会明确警告不是强沙盒。
- 清理/归档只能解决评测产物泄漏；GUI 应用自己的会话历史仍建议用独立 OS 用户/容器/VM 隔离。

## 7. 人工 / 盲评

媒体题按“硬性规格通过即通过”计分：`task_score=100`、`task_pass=true`。质量分单独记录在 `media.quality_score`，未评审时 `media.quality_pending=true`，作为人工评注，不阻塞通过。

**实现方式不限**：生成模型、代码逐帧/动画渲染、ffmpeg、skill、外部 API、生成图片作为中间素材都可以。题面要求 agent 在 `generation-notes.md` 或 `RESPONSE.md` 中说明所用方法、工具/脚本和素材来源；未说明的方法会记入质量评注，但不单独改变硬性通过结果。不要用黑帧/纯色/无关画面凑规格，内容质量仍由人工评注。

媒体任务的质量分仍建议人工评审：

```bash
# 1. 生成匿名评审表
python3 -m evalkit review init --run runs/<run_id>

# 2. 复制 review-sheet.json 为 scores.json，填写 quality 和 checks
# 3. 回写并重新计分
python3 -m evalkit review apply --run runs/<run_id> --scores scores.json
```

`review init` 会把 `output/` 或 `workspace/` 里的图片/视频复制成 `A1.png`、`A2.mp4` 等匿名文件，并生成映射表。映射表写在 `run_dir/review-map.json`，不在匿名评审目录里；评审表本身不含候选名称。评审表默认包含任务定义的质量维度（如 `visual_quality`、`consistency`、`motion`）。

如果任务是 `verification.mode = "manual"`，评审表还会列出所有人工验收项（`passed: true/false`）。

AI 辅助评审可以写成一个普通的验收命令（例如 `verify/judge.py` 调模型并输出 `checks` 或 `media.quality`），引擎会把它记成证据；主观质量仍建议保留人工盲评，不让 AI 单独决定成绩。

## 8. 汇总与档位

`report` 按 run-record 的 `category`、`axis`、`task_points` 聚合：

- 开发分：`category=development` 的加权平均。
- 理解分：`category=understanding` 的加权平均。
- 核心分：开发 + 理解，按实际执行任务的分值重新归一。
- 开发通过率：开发类非计分任务的通过次数 / 运行次数。
- 媒体底线：`media_floor=true` 的任务状态；图片和视频各自至少 `partial` 才算通过。
- 档位：
  - A：核心 ≥80，开发 ≥75/80，媒体底线通过。
  - B：核心 ≥60，开发 ≥60；或媒体底线缺失（开发专用）。
  - C：核心 <60 或开发 <60。

矩阵图例：`✓` 通过、`S` 纯计分、`P` 部分/待评审、`T` 超时、`F` 失败、`-` 未运行。

### 8.1 AI judge 并入主报告

对 run 执行 `evalkit judge run` 后，`report` 会自动读取 `run-record.json` 的 `judge.overall`，在 `summary.md` 增加 **AI Judge（实现质量）** 表：

| 字段 | 含义 |
|---|---|
| 数据集 | 仅变体运行显示，例如 `hard` |
| 自动分 | 任务自动验收分 |
| Judge 分 | AI judge 的 0–100 综合分 |
| 差值 | Judge 分 − 自动分，负数表示自动验收偏宽 |
| 置信度 | Judge 自报置信度 |
| 建议 | `accept` / `review` / `reject`，多次运行取最严 |
| 红旗 | 该任务所有运行的 red flags 数量 |

`summary.json` 的候选级 `judge` 字段包含 `runs`、`mean_score`、`mean_delta_vs_auto`、`recommendations`、`red_flags_total`。

注意：judge 分**不改变**自动分、通过率和 T1–T5 档位，只作为实现质量与验收盲区的旁证。正式结论仍以自动验收 + 人工/盲评为准。

能力档次用独立命令：

```bash
python3 -m evalkit tiers \
  --runs runs \
  --config configs/tiers.json \
  --out reports/tiers
```

`configs/tiers.json` 定义 T1–T5 的门槛；`tiers.md` 显示 `✓` 已确认、`P` 暂定、`✗` 未通过、`—` 缺少运行。

### 8.2 Scorecard（硬指标 + 维度）

`evalkit scorecard` 把一次 run 整理成统一评分卡：

```bash
python3 -m evalkit scorecard --run runs/<run_id>
python3 -m evalkit scorecard --run runs/<run_id> --human reviews/<run_id>.json
```

- **硬指标**：`task_score`、`task_pass`、required checks、critical failures、媒体硬性通过、耗时；只来自自动验收，AI/human 不能覆盖。
- **标准维度**：按 `configs/dimensions.json` 的 profile 固定维度，默认由 AI judge 填充。
- **人工评分**：`human-review.json` 可选，可以覆盖 AI 分或补充维度；每个维度带 `source: ai|human|missing`。
- **quality index**：维度分加权换算 0–100，只作质量参考，不改变自动通过和 T1–T5 档位。

详细格式见 [SCORECARD.md](SCORECARD.md)。

## 9. 新增任务

最快路径：

```bash
python3 -m evalkit init-task --id my-task --out tasks/my-task --repeats 1
python3 -m evalkit validate --tasks tasks
python3 -m evalkit run --task my-task --agent dryrun --config configs/agents.example.json --out /tmp/try
```

模板包含 `task.json`、`prompt.md`、`rubric.json`、`verify/verify.py`、`DESIGN.md`、`CUSTOM_SCORING.md`。先改题面和 `task.json`，再改 rubric 与 verifier；`repeats` 默认 1，自定义评分参考 `CUSTOM_SCORING.md`。

先填 `tasks/_template/DESIGN.md` 的设计卡（测什么、测试方法、验证方法、评分方法），再落地成任务包。

```bash
python3 -m evalkit init-task \
  --id d1-booking \
  --out tasks/d1-booking \
  --category development \
  --title "会议室预约应用" \
  --points 21 \
  --time-limit 2700
```

然后：

1. 改 `prompt.md`：只写公开要求。
2. 改 `rubric.json`：required 与权重。
3. 改 `verify/verify.py`：独立验收，输出 JSON。
4. 把输入放进 `fixtures/`。
5. `python3 -m evalkit validate --tasks tasks`。
6. 用 dryrun 或真实 agent 试跑。

### 9.1 开发类

- 验收脚本可以调用 `npm ci`、`npm test`、Playwright、SQLite 查询。
- 建议把构建、API、浏览器检查拆成多个命令，便于定位失败。
- 超时与部分产物会自动保留，验收脚本仍可读取 `workspace/`。

### 9.2 图像类

- 硬性检查：文件存在、格式、尺寸、比例。
- 质量维度：`visual_quality`、`consistency`，用 `review` 盲评。
- 任务包声明 `media_floor: true`，`points: 0`。

### 9.3 视频类

- 用 `ffprobe` 检查时长、编码、分辨率、音轨。
- 用 `ffmpeg` 抽帧辅助；完整播放仍由人评审。
- 质量维度：`visual_quality`、`consistency`、`motion`。

## 10. 测试

```bash
python3 -m unittest discover -s tests -v
```

当前覆盖：任务加载与校验、加权/计数/F1/自定义/媒体评分、dryrun 运行、超时、manual 运行后补验收、汇总与档位。

## 11. 当前边界

- **没有容器隔离**：agent 默认在 `workspace/` 下运行，但不是沙箱。跑不可信 agent 时，请把它放进容器/VM，并限制出网与凭据。
- **闭卷需要显式启用**：不启用 `isolation.mode=bwrap` 时，agent 可能读到整个文件系统；正式跑请使用 `configs/agents.json` 的 bwrap 配置，或外层容器只挂载 `workspace/`。未启用隔离的运行结果标记为“非闭卷”。
- **不自动抓 token/费用**：`cost` 字段是占位，需要从产品账单或调用日志回填。
- **不自动做统计显著性**：重复运行会聚合均值、极差和通过次数，但样本量判断仍由报告阅读者完成。
- **验收脚本是可信代码**：任务包可以执行任意命令，只加载自己编写的任务包。
- **报告是 MVP**：输出 JSON + Markdown，尚未做交互式看板。
