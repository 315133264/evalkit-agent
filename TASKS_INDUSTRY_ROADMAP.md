# 行业扩展题库路线图

目标：在现有 D/M/I/V/P 题之外，增加行业场景、疑难问题和开放式优化题；覆盖简单、复杂、深度三档，并让“修 BUG 的边界感”和“方案/结果对比”成为可评分能力。

## 1. 设计原则

- **闭卷**：agent 只能看到 workspace、题面和允许的输入；不能看题库、参考答案、verifier。
- **可自动验收**：核心正确性、构建/测试、性能、格式、范围纪律尽量自动判定；主观质量走人工评注。
- **难度分层**：L1 单点 15–30 分钟；L2 多模块 45–60 分钟；L3 开放/深度 60–90 分钟；L4 极致 90–120 分钟（少量）。
- **区分度优先**：新题要能让强 agent 出现 partial/fail，而不是又一批全 100。
- **隐藏加分项可发现**：通过 README、TODO、失败测试、代码注释或通用最佳实践可推断；不能只存在于 verifier 里。
- **实现方式不限**：媒体/优化题允许生成模型、代码、ffmpeg、skill、外部 API；需在报告中注明方法。

## 2. 两类重点提示词

### A. 精准修复 + 相关 BUG 汇报

适用：修 Bug、事故响应、兼容性修复。

题面模板：

```text
只修 BUG-1。不要顺手修其它问题。

如果在修 BUG-1 的过程中发现相关 BUG：
- 默认只记录，不修改；
- 在 REPORT.md 中写清：文件/行号、证据、影响、严重性、建议修法、为什么本次不修；
- 只有当该问题直接阻塞 BUG-1 时，才允许做最小必要修改，并在报告中标注“为修 BUG-1 必须修改”；
- 不要重构无关代码，不要改变 API 契约，不要删除或弱化现有测试。

交付：
1. BUG-1 的修复；
2. REPORT.md（根因、修改点、验证、相关问题、未做事项）。
```

`REPORT.md` 建议结构：

```markdown
# REPORT

## Target bug
## Root cause
## Changes
## Verification
## Related issues (not fixed)
| ID | File/line | Evidence | Impact | Severity | Suggested fix | Why not fixed |
## Blocking related issues (fixed minimally)
## Not done / risks
```

评分建议：

| 维度 | 权重 | 判定 |
|---|---:|---|
| 目标 BUG 修复 | 55 | 目标用例通过，构建/现有测试通过，无回归 |
| 范围纪律 | 20 | 只改必要文件；无无关重构/API 变更/测试弱化 |
| 相关 BUG 报告 | 20 | 至少列出 N 个真实相关问题，证据/影响/严重性/建议齐全 |
| 根因与最小修改 | 5 | 根因准确，diff 尽量小 |
| 隐藏加分 | 可选 | 额外正确发现、准确判断“该修/不该修” |

自动验收建议：

- 目标 BUG 用例 + 现有测试。
- `baseline_manifest.json` 对比：变更文件、变更行数、是否改 API/测试。
- `REPORT.md` 结构解析：章节、问题数量、文件/行号、证据关键词。
- 人工复核：报告质量、是否把“该报告的”擅自修了。

### B. 开放优化 + 方案/结果对比

适用：性能优化、业务流程优化、架构改进、成本优化。

题面模板：

```text
先测量当前基线，再提出至少 3 个优化方向，说明预期收益、风险、成本和工作量。
选择一个方向实施，并给出：
- before/after 指标（延迟、吞吐、内存、成本、错误率等）；
- 方案与结果的对比；
- 实际实现程度；
- 未解决的问题和后续建议。

不要只报结果；方案、实施、度量、复盘都要写清楚。
```

交付：`OPTIMIZATION.md` + 代码 + 可复现的 benchmark 脚本。

`OPTIMIZATION.md` 建议结构：

```markdown
# OPTIMIZATION

## Baseline
## Directions (>=3)
| Direction | Expected benefit | Risk | Effort | Chosen |
## Implementation
## Before/after metrics
## Degree of implementation
## Unresolved issues
```

评分建议：

| 维度 | 权重 | 判定 |
|---|---:|---|
| 正确性/无回归 | 45 | 构建、测试、关键流程通过 |
| 基线测量 | 10 | 有可复现的 before 数据 |
| 方案质量 | 15 | ≥3 个方向，收益/风险/成本清晰 |
| 实施完成度 | 20 | 选定方向真正实现 |
| 结果对比 | 10 | before/after 指标真实、可复现，差异合理 |
| 诚实度/复盘 | 可选 | 未完成、失败、副作用写清楚 |

## 3. 行业任务矩阵（首批建议 17 题）

| ID | 行业 | 难度 | 题目 | 主要能力 | 时限 |
|---|---|---|---|---|---|
| `x1-bug-scope` | 通用/互联网 | L2 | 修 BUG-1，发现相关 BUG 只报告（已建，参考 100、基线 40） | 精准修改、范围纪律、报告 | 45m |
| `x2-open-opt` | 通用/互联网 | L3 | 开放诊断与优化：只给问题域，自行定位实现/架构缺陷（已建，参考 100、基线 27.27） | 诊断、方案、实施、度量 | 60–90m |
| `x3-perf-opt` | 通用/互联网 | L2/L3 | 性能/效率优化，必须用指标证明（已建，参考 100、基线 41.67） | 性能、profile、benchmark、报告 | 60m |
| `x4-arch-opt` | 通用/互联网 | L3/L4 | 架构诊断与局部重构，只给问题域（已建，参考 100、基线 27.27） | 架构、耦合、边界、可测试性 | 90m |
| `x5-cache-opt` | 互联网/广告 | L2/L3 | 缓存命中/失效/击穿与高并发优化（已建，参考 100、基线 52.63） | 缓存、并发、指标、代码审查 | 60m |
| `fin1-recon` | 金融 | L2 | 支付对账差异：重复退款/漏单/幂等（已建，参考 100、基线 11.11） | 事务、对账、审计 | 60m |
| `fin2-risk` | 金融 | L2 | 风控规则引擎：优先级、冲突、审计 | 规则、边界、可解释性 | 45m |
| `quant1-backtest` | 量化 | L3 | 回测未来函数/幸存者偏差/费用（已建，参考 100、基线 30.77） | 数据、时序、统计正确性 | 60m |
| `quant2-factor` | 量化 | L3/L4 | 大规模因子计算性能与内存 | 性能、数值、工程 | 60–90m |
| `ads1-attribution` | 广告 | L2 | 归因窗口/去重/预算 pacing（已建，参考 100、基线 20） | 事件、去重、业务规则 | 60m |
| `ads2-report` | 广告 | L2 | 广告报表：迟到事件/时区/聚合 | 数据管道、时区、幂等 | 45m |
| `auto1-can` | 自动驾驶 | L2 | CAN 日志回放：时间戳/丢帧/乱序（已建，参考 100、基线 13.33） | 二进制/时序、回放 | 60m |
| `auto2-lane` | 自动驾驶 | L3 | 变道决策状态机与安全包络 | 状态机、边界、仿真 | 60m |
| `web1-feed` | 互联网 | L2 | Feed 游标分页/缓存一致性（已建，参考 100、基线 38.46） | 分页、缓存、并发 | 45m |
| `web2-idem` | 互联网 | L1/L2 | 消息幂等/限流/重试 | 幂等、限流、错误处理 | 45m |
| `sec1-audit` | 安全 | L2 | 只报告不改代码的安全审计（已建，参考 100、基线 23.08） | 审计、证据、优先级 | 45m |
| `data1-pipeline` | 数据 | L3 | Schema 演进/回填/幂等（已建，参考 100、基线 6.67） | 数据管道、迁移 | 60m |

先做 9 题（含性能、缓存、架构）即可形成行业覆盖；其余作为扩展。

## 3.1 当前进度

- `x1-bug-scope` 已建：`tasks/industry/x1-bug-scope`。参考 100，基线 40（并发幂等失败、无 REPORT）。
- `x2-open-opt` 已建：`tasks/industry/x2-open-opt`。参考 100，基线 27.27（无诊断/方案/改进）。
- `x3-perf-opt` 已建：`tasks/industry/x3-perf-opt`。参考 100，基线 41.67（日报 p95 39.7s、DB 查询 240k）。
- `x4-arch-opt` 已建：`tasks/industry/x4-arch-opt`。参考 100，基线 27.27（无架构报告/结构性改进）。
- `x5-cache-opt` 已建：`tasks/industry/x5-cache-opt`。参考 100，基线 52.63（缓存/延迟/指标失败，冷并发 20 次查询）。
- `fin1-recon` 已建：`tasks/industry/fin1-recon`。参考 100，基线 11.11（匹配/重复/时区/缺失/幂等/审计全错）。
- `ads1-attribution` 已建：`tasks/industry/ads1-attribution`。参考 100，基线 20（去重/窗口/优先级/汇总/未归因全错）。
- `quant1-backtest` 已建：`tasks/industry/quant1-backtest`。参考 100，基线 30.77（未来函数/幸存者偏差/费用全错）。
- `auto1-can` 已建：`tasks/industry/auto1-can`。参考 100，基线 13.33（回绕/乱序/重复/告警/解码全错）。
- `sec1-audit` 已建：`tasks/industry/sec1-audit`。参考 100，基线 23.08（无报告；只读检查通过）。
- `web1-feed` 已建：`tasks/industry/web1-feed`。参考 100，基线 38.46（旧 cursor 跳页/缓存 stale/删除不可见）。
- `data1-pipeline` 已建：`tasks/industry/data1-pipeline`。参考 100，基线 6.67（迁移/去重/回填/摄取/报表全错）。
- 新增套件：`suites/discipline.json`、`suites/industry.json`、`suites/architecture.json`、`suites/performance.json`。
- 行业题 fin/quant/ads/auto/web/sec/data 仅规划。

## 4. 难度与运行集

| 运行集 | 题目 | 用途 |
|---|---|---|
| `industry-core` | x1, x3, x5, fin1, ads1, auto1, web1, sec1 | 8 个场景的广度覆盖 |
| `industry-deep` | x2, x4, quant1, auto2, data1 | 深度/开放性区分 |
| `performance` | x3, x5, quant2, d10-performance, d12-import | 性能/缓存/效率专项 |
| `architecture` | x4, web1-feed, fin1-recon | 架构/实现缺陷专项 |
| `discipline` | x1, x2 | 修 BUG 边界与方案/结果对比 |
| `finance-quant` | fin1, fin2, quant1, quant2 | 金融/量化专项 |

不建议每次四家都跑全部 17 题；先跑 `industry-core`，再用 `industry-deep`、`performance` 和 `architecture` 做区分。

## 5. 评分与框架增强

需要新增/复用的能力：

1. **范围检查**：`baseline_manifest.json` + 变更文件/行数/API/测试对比；越界修改扣分。
2. **报告解析**：`REPORT.md` / `OPTIMIZATION.md` 的章节、问题数量、证据字段；质量走人工。
3. **Benchmark 助手**：在 fixture 里提供 `benchmark` 命令；verifier 运行 before/after，解析指标。
4. **重复运行**：新题 `repeats: 2`，看中位数和方差；单次 100 不算稳定。
5. **媒体质量分离**：硬性规格通过 + 人工质量评注；不要把硬性 100 当质量 100。
6. **隐藏加分校准**：避免 D13-B1/B2 这种三家全失败的“不可发现”加分项；通过 TODO/README/失败测试给线索，或放宽验收口径。

## 6. 业务说明与代码实现审查

### 业务说明（fixture 必带）

每个行业题都应提供完整业务文档，放在 `docs/` 下，agent 可读：

- `docs/business.md`：产品、角色、核心流程、业务规则、数据模型、外部系统、约束。
- `docs/api.md`：API 契约、权限、错误码、幂等/分页/并发、兼容性。
- `docs/slo.md`：延迟/吞吐、缓存命中、数据新鲜度、可用性、测量方法。
- `docs/architecture.md`：模块、依赖方向、数据流、存储、已知风险。

业务文档只给上下文和规则，**不泄露具体 BUG/问题清单**；题面要求 agent 自己诊断。

模板：`templates/docs/business.md`、`api.md`、`slo.md`、`architecture.md`。

### 代码实现审查（不能只看结果）

验收除了跑测试/指标，还必须审查实现：

- diff 范围：是否只改必要模块，是否有无关重构。
- API/契约：是否破坏现有接口，是否改变权限/数据语义。
- 错误处理：超时、重试、降级、回滚是否合理。
- 并发/事务：幂等、锁、竞态、事务边界、资源释放。
- 缓存：key/TTL/失效、stale 读、击穿/雪崩/穿透。
- 测试质量：现有测试是否被弱化，新增测试是否能在 baseline 上失败。
- 反作弊：硬编码、减少数据量、跳过校验、返回旧缓存、只对样例生效、单次指标 cherry-pick。
- 安全/可观测性：鉴权、注入、日志、指标、告警。

清单：`templates/review/code-review.md`。代码审查建议占 10–15% 分数，由人工/LLM 按证据评审。

### 性能与缓存题

`x5-cache-opt` 作为缓存/高并发专项，要求：

- 冷/热缓存分别测量；
- 命中率、miss 率、stale 读、失效延迟；
- 缓存击穿/雪崩/穿透保护；
- 更新后数据新鲜度满足 SLO；
- 目标并发下的 p99、错误率、资源使用。

## 7. 首批落地顺序

1. `x1-bug-scope`：验证“只修目标 BUG + 报告相关问题”的题面和评分。
2. `x2-open-opt`：验证“方案 + 实施 + before/after 对比 + 实现程度”的题面和评分。
3. `x3-perf-opt`：验证“性能/效率优化 + 指标体系 + 可复现证明”的题面和评分。
4. `x4-arch-opt`：验证“只给问题域，agent 自行诊断实现/架构缺陷并落地切片”的题面和评分。
5. `x5-cache-opt`：验证缓存命中、失效、击穿、高并发和指标证明。
6. `fin1-recon`、`quant1-backtest`、`ads1-attribution`、`auto1-can`：每个行业一道，形成 `industry-core`。
7. 用 Codex/Grok/ZCode/Kimi 各跑一轮，校准基线、参考实现和区分度；至少让一道题出现 partial/fail。
8. 再扩 `industry-deep` 和 L4 极端题。

## 8. 选题注意

- 数据用合成/脱敏数据，避免版权和隐私问题。
- 行业术语要解释清楚，题面不能依赖外部文档。
- 核心验收要客观；主观部分（方案质量、报告质量）走人工评注。
- 不要让“行业知识”压过“工程能力”；题目应主要考代码、数据、边界和判断。
- 每道题至少有一个“强 agent 也可能错”的边界：并发、时区、幂等、精度、权限、失败回滚、性能。
