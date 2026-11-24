---
name: evalkit
version: 0.1.0
description: "Use this skill when an AI agent needs to evaluate other AI agents with the evalkit framework: author or extend closed-book task packs, run one or more candidate agents, verify and score results, run an AI judge for code/report/quality review, and produce comparison or selection reports. Also use for troubleshooting the harness, task templates, isolation, quotas, and judge packets."
metadata:
  requires:
    bins: ["python3", "node", "npm", "bwrap"]
---

# evalkit：AI Agent 评估 AI Agent

**核心定位**：一个 AI agent 作为评估者，使用本框架测试其他多个 AI agent 的能力。框架负责题目、闭卷隔离、自动验收、评分、报告；AI judge 负责实现质量、诊断/方案、报告诚实度和红旗检查。

## 适用场景

- “帮我评测 Codex / ZCode / Kimi / Grok 的能力”
- “给这个 agent 跑一套核心/进阶/行业题”
- “新增一道题，包含 fixture、verifier、reference 和 baseline”
- “用 AI agent 评审这些 run 的代码质量和实现风险”
- “比较几个 agent，给出选型建议”
- “排查闭卷隔离、配额、ZCode/Grok GUI、judge 配置问题”

## 开始前必须遵守

1. **闭卷**：候选 agent 只能看到 workspace、题面和允许的输入；不能看 `tasks/`、`solution/`、`verify/`、旧 run、判分脚本。
2. **一次只跑一个候选**：Grok 的 root-hide 会临时隐藏题库/旧 run；不要和需要读题库的进程并行。
3. **冻结配置**：模型、effort、隔离、任务版本、judge 模型在开跑前冻结；中途换配置的结果不可比。
4. **配额/认证中断即停**：`service_error` 默认停止 suite，记录剩余任务；不要把中断算成能力失败。
5. **AI judge 交叉评估**：尽量不要用候选同族模型评自己；同族 judge 必须标注并人工抽查。
6. **100 分不等于完美**：媒体 100 是硬性规格通过；开发 100 是所有 required 通过；实现质量看 judge/人工。
7. **不伪造结果**：run-record、verification、judge-scores 都是证据；不要手改分数来“修”结论。

## 快速开始

```bash
# 0. 进入仓库，确认环境
cd <evalkit-repo>
export EVALKIT_ROOT="$PWD"
skills/evalkit/scripts/check.sh

# 1. 校验题库
python3 -m evalkit validate --tasks tasks
python3 -m unittest discover -s tests -q

# 2. 跑单题 / 套件（示例）
python3 -m evalkit run --task x5-cache-opt --agent codex \
  --config configs/agents.json --out runs --prune

python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent codex --config configs/agents.json --out runs/codex-core --prune

# 3. 汇总
python3 -m evalkit report --runs runs/codex-core --out reports/codex-core

# 4. AI judge
python3 -m evalkit judge init --run runs/<run_id>
python3 -m evalkit judge run --run runs/<run_id> --config configs/judge.json
python3 -m evalkit judge report --runs runs --out reports/ai-review
```

## 完整工作流

### 0. 读框架

按顺序读：

1. `README.md`
2. `HARNESS.md`（任务包、验收、评分、CLI、隔离）
3. `FRAMEWORK.md`（维度、权重、档位、决策）
4. `JUDGE.md`（AI judge、匿名包、交叉评估）
5. `COVERAGE.md`（题库覆盖及分级标准）

### 1. 检查环境

```bash
python3 -m evalkit doctor --config configs/agents.json
python3 -m evalkit config-check --config configs/agents.json
python3 -m evalkit isolation-check --config configs/agents.json
```

需要：Python 3.11+、Node/npm（部分题）、bwrap（Codex/Kimi/ZCode）、Playwright（D1/D3/M1）、ffmpeg/ffprobe（媒体题）。

### 2. 配置候选

`configs/agents.json` 每个 agent 至少包含：

- `command` 或 `builtin`
- `model` / `reasoning_effort`（可控制时）
- `isolation`（`bwrap` / `root-hide` / `none`）
- `closed_book`（模型不可控 agent）
- `timeout_grace_seconds`

不要把候选的 API key、token 写进题面、报告或 judge packet。

### 3. 选套件

| 套件 | 用途 |
|---|---|
| `suites/core.json` | 核心 9 题：开发 + 媒体底线 |
| `suites/advanced.json` | 进阶开发/媒体/大模块 |
| `suites/performance.json` | 性能/缓存：x3/x5/d10/d12 |
| `suites/discipline.json` | x1/x2：精准修复/开放诊断 |
| `suites/industry.json` | x1–x5：修 BUG、开放、性能、架构、缓存 |
| `suites/popular.json` | P1/P2/P3 |
| `suites/media.json` | I1/I2/V1/V2 |
| `suites/hard.json` | X1–X5 + WEB1/FIN1/SEC1 + D8–D12 hard 变体（加 `--dataset hard`） |

先跑 smoke，再跑核心，最后进阶/行业。不要一上来全量跑。

### 4. 运行

- 单题：`evalkit run`
- 套件：`evalkit run-suite`
- 评分卡：`evalkit scorecard --run <run_id>`（硬指标 + AI 维度 + 可选人工评分）
- `--prune` 清理 node_modules/codex 缓存
- `--repeats` 覆盖重复次数
- `--seed` 固定随机源；`--dataset hard` 运行 hard 变体，报告按 `task@hard` 分组
- `--timeout` 只用于单次 extended-time 诊断，必须标注，不能和标准时限混排
- 中断后：记录已完成的 run、剩余任务、错误原因；不要静默跳过

### 5. 验收与评分

运行后自动产出：

- `verification.json`：自动检查
- `score.json`：任务分/通过
- `run-record.json`：完整证据
- `workspace/`：候选产物
- `output/`：验收截图、DB、媒体

人工/媒体质量：

```bash
python3 -m evalkit review init --run runs/<run_id>
python3 -m evalkit review apply --run runs/<run_id> --scores scores.json
```

### 6. AI judge

见 `references/judging.md`。核心规则：

- `judge init` 生成匿名包（不含候选名/vendor/run_id）
- `judge run` 用配置的 judge agent 输出结构化 JSON
- `judge report` 聚合
- 优先交叉模型；同族 judge 标注并人工抽查
- Judge 分不自动改 task_score；它是质量/风险意见

### 7. 汇总与决策

```bash
python3 -m evalkit report --runs runs --out reports
python3 -m evalkit tiers --runs runs --config configs/tiers.json --out reports/tiers
```

报告要同时给出：

- 能力矩阵、维度分、通过率
- 媒体底线 vs 质量
- 自动分 vs judge 分
- 失败/部分/超时/服务中断
- 置信度、样本量、重复次数、时间/成本
- 选型建议 + 适用场景 + 风险

不要用单一总分排名；先按场景/档位筛选，再看 judge/质量/稳定性。

### 8. 归档

旧 run/报告用：

```bash
python3 -m evalkit archive runs/<old> reports/<old> --out archives
```

`archives/` 必须保持在 Grok/ZCode 闭卷隐藏路径中。

## 新增题目

优先用模板：

- `tasks/_template/`
- `templates/prompts/bug-scope.md`（X1）
- `templates/prompts/open-opt.md`（X2）
- `templates/prompts/perf-opt.md`（X3）
- `templates/prompts/arch-opt.md`（X4）
- `templates/docs/business.md` / `api.md` / `slo.md` / `architecture.md`
- `templates/review/code-review.md`

题目必须包含：

1. `task.json`：id、version、category、axis、time_limit、fixtures、verification、scoring、metadata.judge_profile
2. `prompt.md`：目标、边界、交付、公开验收
3. `fixtures/`：可运行代码 + 完整 `docs/`
4. `verify/verify.py`：自动验收 + 反作弊
5. `rubric.json`：required/bonus/weights
6. `solution/`：参考实现（dryrun 100）
7. baseline：去掉 solution 后跑 dryrun，分数应明显低于参考

详见 `references/task-authoring.md`。

## 关键命令

```bash
evalkit list --tasks tasks
evalkit validate --tasks tasks
evalkit doctor --config configs/agents.json
evalkit run --task <id> --agent <id> --config configs/agents.json --out runs --prune
evalkit run-suite --suite suites/core.json --tasks tasks --agent <id> --config configs/agents.json --out runs --prune
evalkit verify --run runs/<run_id>
evalkit score --run runs/<run_id>
evalkit report --runs runs --out reports
evalkit tiers --runs runs --config configs/tiers.json --out reports/tiers
evalkit judge init --run runs/<run_id>
evalkit judge run --run runs/<run_id> --config configs/judge.json
evalkit judge report --runs runs --out reports/ai-review
evalkit isolation-check --config configs/agents.json
evalkit archive runs/<old> --out archives
```

## 参考

- `references/install.md`：安装、依赖、Playwright、开源检查
- `references/task-catalog.md`：29 个任务、校准、套件、选择建议
- `references/task-authoring.md`：题目结构、fixture、verifier、baseline、校准
- `references/running.md`：配置、隔离、套件、配额、超时、归档
- `references/judging.md`：judge 配置、匿名校验、profile、schema、限制
- `references/troubleshooting.md`：ZCode/Kimi/Grok、bwrap、端口、权限
- `references/decision.md`：如何读结果、100 饱和、媒体质量、选型

## 脚本

```bash
# 全量检查：单测 + validate + doctor
EVALKIT_ROOT="$PWD" skills/evalkit/scripts/check.sh

# 跑套件
EVALKIT_ROOT="$PWD" skills/evalkit/scripts/run-suite.sh suites/core.json codex runs/codex-core

# 跑 judge
EVALKIT_ROOT="$PWD" skills/evalkit/scripts/judge.sh runs/<run_id> configs/judge.json
```

## 不要做

- 不要让候选 agent 看题库/参考答案/verifier。
- 不要在同一时间并行跑 Grok root-hide 和其它需要读题库的任务。
- 不要把 `service_error`/超时/认证失败算成能力失败。
- 不要用同族 judge 单独决定结论。
- 不要用一次 100 分宣称稳定；至少看重复和 judge。
- 不要为了“好看”修改 run-record/verification。
