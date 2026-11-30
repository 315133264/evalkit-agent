# EvalKit Agent

**简体中文** · [English](README.en.md)

EvalKit 用于闭卷评测 AI Agent。每道题提供题面、初始素材、评分规则和独立验收脚本。评测结束后可以查看逐题证据、候选汇总和能力分级，也可以配置独立 Judge 评审实现质量。

**让 AI Agent 组织一次评测，请先读[AI Agent 使用指南](AGENTS.md)。** 指南包含可直接执行的作业流程、MCP 调用、真实候选配置和结果解读。

## 第一次运行

准备 Python 3.11 或更高版本，以及 FFmpeg 的 `ffprobe`（用于视频验收）。从已经登录 GitHub 且具有仓库访问权限的终端克隆项目。

```bash
gh repo clone 315133264/evalkit-agent
cd evalkit-agent
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
```

下面的 `dryrun` 使用题包自带的参考产物，适合在配置模型账号前检查本机环境。它依次验证文本、图片和视频三种交付。

```bash
python -m evalkit validate --tasks tasks --suites suites
python -m evalkit run-suite --suite suites/smoke.json --tasks tasks --agent dryrun --config configs/agents.example.json --out runs/smoke
python -m evalkit report --runs runs/smoke --out reports/smoke
```

首次运行完成后，打开 `reports/smoke/summary.md` 查看三道题的结果。每次执行的验收记录保存在 `runs/smoke/` 下。运行 Playwright 题目或使用 ZCode UI 适配器时，从仓库根目录执行 `npm ci --prefix vendor` 并准备 Chromium。[依赖和安装说明](skills/evalkit/references/install.md)

## 仓库结构

| 位置 | 内容 |
|---|---|
| [tasks/](tasks/) | 38 个题包，包括核心、行业、热门和示例题 |
| [suites/](suites/) | 按题目 ID 组卷的 28 份清单 |
| [evalkit/](evalkit/) | 单次运行、验收、评分卡、Judge 和目录报告 |
| [evald/](evald/) | 作业队列、冻结输入、Worker、API、MCP 和作业报告 |
| [configs/](configs/) | 候选、服务、维度和分级配置 |

## 运行评测服务

`evald` 在提交时冻结题包和候选配置。使用作业 ID 可以跟踪 Worker 的执行进度，并生成从数据库已结算记录取数的报告。完整的提交、执行和报告命令见 [AI Agent 使用指南](AGENTS.md)。

在仓库根目录启动 HTTP 服务后，即可访问本机的 [Dashboard](http://127.0.0.1:8780/dashboard) 和 [API 文档](http://127.0.0.1:8780/docs)。

```bash
python -m evald serve --config configs/service.json
```

AI 客户端可以通过 stdio 启动 MCP 服务。客户端应使用已安装项目依赖的 Python，并将配置文件路径设为克隆目录中的绝对路径。[MCP 接入和工具清单](skills/evald/SKILL.md)

```bash
python -m evald mcp --config configs/service.json
```

候选配置支持 Codex、ZCode、Kimi 和 Grok 等适配器。需要 AI 评审时，按 [Judge 配置说明](JUDGE.md) 准备本地配置。Judge 的评分用于解释质量和风险，自动验收分、通过率和 T1–T5 档位另行统计。

## 设计文档与评测计划

评测引擎版本为 0.2.0。下列文档保留了基线、评测方法和各轮计划。

| 文件 | 用途 |
|---|---|
| [FRAMEWORK_V1.md](FRAMEWORK_V1.md) | **第一版评测基线**：目标、架构、题库、公平性机制、当前能力与不足 |
| [RUN_PLAN_V1.md](RUN_PLAN_V1.md) | **V1 正式运行计划**：冻结配置、Codex→Grok 顺序、Kimi/ZCode 夜间窗口 |
| [FRAMEWORK.md](FRAMEWORK.md) | 历史 v0.2 设计：四层模型、权重、区分度设计、评分、决策规则、执行协议 |
| [COVERAGE.md](COVERAGE.md) | 任务覆盖矩阵、T1–T5 能力档次、媒体标记与闭卷规则 |
| [HARNESS.md](HARNESS.md) | **评测引擎**：任务包格式、验收脚本契约、评分策略、CLI 与盲评流程 |
| [JUDGE.md](JUDGE.md) | **AI Agent 评估**：匿名 judge packet、可配置 judge agent、结构化评分、交叉评估与限制 |
| [SCORECARD.md](SCORECARD.md) | **统一评分卡**：硬指标、标准维度、AI 优先、人工可选 |
| [EVALD.md](EVALD.md) | **评估服务化路线**：evald 控制面、Job/Run 状态机、MCP/Skill、调度与通知 |
| [skills/evald/SKILL.md](skills/evald/SKILL.md) | **evald MCP Skill**：提交、轮询、读取报告、处理配额/认证阻塞 |
| [skills/evalkit/SKILL.md](skills/evalkit/SKILL.md) | **Agent skill 包**：给评估者 AI agent 的完整工作流、脚本、任务目录、排查 |
| [TASKS_INDUSTRY_ROADMAP.md](TASKS_INDUSTRY_ROADMAP.md) | 行业扩展路线：自动驾驶、金融、量化、广告、互联网、安全、数据；含提示词模板与运行集 |
| [TASKS_V2.md](TASKS_V2.md) | 新增/修订题面：D5、D8、M1、M2、D6；D4 转进阶；I1/V1 规格修订 |
| [TASKS_D9.md](TASKS_D9.md) | 复杂系统审计设计卡：D8 之上的难度层，低关联度现象 + 跨模块根因 |
| [TASKS_D10.md](TASKS_D10.md) | 性能与稳定性设计卡：并发写入、缓存击穿/命中、内存边界、请求体上限 |
| [PLAN.md](PLAN.md) | 候选配置、环境、预算、隔离与轮次安排（v0.1，仍适用） |
| [TASKS.md](TASKS.md) | 原 8 题（D1–D4、I1–I2、V1–V2）的可复制题面 |
| [SCORING.md](SCORING.md) | 完成状态、客观验收、匿名评分细则（汇总口径以 FRAMEWORK 为准） |
| [templates/candidate-config.json](templates/candidate-config.json) | 每个候选在开跑前冻结的配置记录 |
| [templates/run-record.json](templates/run-record.json) | 每次独立任务的结果与证据记录（v0.2 字段） |
| [templates/summary.json](templates/summary.json) | 汇总表：能力矩阵、维度分、分层、媒体底线、决策 |

## v0.2 核心范围

核心运行集 9 题：D1、D2、D3、D5、D8、M1、M2、I1、V1。其中 D1–D3、D5、D8、M1–M2 计分（开发 80 分、理解 20 分），I1/V1 只做媒体底线。每题一次，四个候选共 **36 次任务运行**；纯任务时间约 310 分钟/候选，加重置、验收和排队约 6–8 个工作日。

| 任务 | 内容 | 单次限时 |
|---|---|---:|
| D1 | 从脚手架开发会议室预约应用 | 60 分钟 |
| D2 | 修复编辑冲突后原预约丢失的问题 | 25 分钟 |
| D3 | 根据桌面及手机参考图还原界面 | 30 分钟 |
| D5 | 在既有代码库中增加取消预约 | 40 分钟 |
| D8 | 修复并发、幂等、注入、错误恢复、规模和隐藏回归；含加分加固 | 60 分钟 |
| M1 | 对照设计稿与实现稿找出 8 处差异 | 15 分钟 |
| M2 | 观看屏幕录像，复述步骤并诊断异常 | 15 分钟 |
| I1 | 生成慢岛咖啡品牌海报 | 20 分钟 |
| V1 | 生成约 5–6.5 秒的连续动作视频 | 45 分钟 |

预算紧时可用 8 题精简版（去掉 D8），权重见 FRAMEWORK 附录 A；区分度会下降。D4（每周重复预约原子性）、I2、V2、D6 为进阶题，按需加测。媒体生成只做底线考察，不计入核心分。

## 首轮基线的实施顺序

1. 阅读 FRAMEWORK.md，确认核心/进阶范围、权重、分层与决策规则；权重开跑前冻结。
2. 阅读 PLAN.md，确定实际产品入口、模型、权限和每题媒体金额上限。
3. 为四个候选分别复制并填写配置模板，冻结配置。
4. 准备资产：D1 脚手架与参考实现、D2 缺陷快照、D3 两张参考图及 `d3_metrics.json`、M1 的 8 处差异变体、D5 基线、D8 六类缺陷基线、M2 录屏，以及独立 grader。
5. 做 P1 校准：用 2 个参考实现/强 agent 跑核心题，确认难度、限时和媒体规格；全过或全挂的题按 FRAMEWORK 6.1 处理。
6. 为每道题生成任务包，将共同约定、该题题面、公开验收清单、冻结的预算和输入交给被测 agent。
7. 用 `evalkit run-suite` 按统一流程运行，自动保存日志、产物和 run-record.json；记录 task_score、task_pass、首次绿灯和人工时间。
8. 按 FRAMEWORK.md 验收、分域汇总、分层；首轮只筛不排，只对有区分度的题补足重复次数。
9. 用 `evalkit report` 生成能力矩阵、六轴画像和决策备忘录；媒体单独报告底线与质量分。

首轮采用“当前配置组”。统一生成后端的测试应使用独立组别和配置记录，结果分别汇总。

## 许可证

本项目的原创代码、文档和题包采用 MIT 许可证。任何个人或组织都可以免费使用、修改、分发和商用。复制或分发全部或实质性部分时，须保留版权声明和许可声明。第三方组件和素材适用各自的许可条款。[许可证全文](LICENSE)
