# Agent 能力评测框架 V1（pilot baseline）

> 定位：**可运行、可复现、可审计的评测基线**，用于判断多个 agent 的相对强弱、擅长领域和 hard 模式稳定性。
>
> 不是：绝对智力排名、最终采购结论、跨模型严格同条件结论。
>
> 代码版本仍为 `evalkit 0.2.0`；本文的 V1 指“评测框架第一版基线”，不是语义化版本号。

## 1. 目标

评测候选：Codex、ZCode、Kimi Code、Grok Bot；OpenCode 作为流程试点。

重点评估开发能力，同时覆盖：

- 开发/修复/维护/架构/性能/安全/审计
- 理解/视觉/多媒体
- 行业任务：金融、广告、量化、自动驾驶、互联网、数据
- hard 模式：并发、幂等、跨时区、跨进程缓存、规模、原子性、注入、权限

输出不是单一分数，而是：

1. 能力矩阵：每个 agent × 每个任务的自动分/通过状态
2. 维度分：开发分、理解分、核心分、开发通过率、媒体底线
3. T1–T5 能力档位
4. AI judge：实现质量、建议、红旗、置信度
5. 效率：耗时、稳定性、人工介入
6. 证据：run-record、验收日志、报告、diff、judge packet

## 2. 评测模型

### 2.1 任务分类

- `category`：development / understanding / image / video / performance / generic
- `axis`：delivery / repair / maintenance / robustness / understanding / media / performance / visual / custom
- `points`：任务权重；0 表示只做专项/进阶观察，不进入核心加权
- `media_floor`：媒体底线任务
- `scored_only`：按修复数量计分，不强行 all-required
- `advanced`：进阶题，不计入核心档位

### 2.2 档位

T1–T5 由独立配置 `configs/tiers.json` 定义，和报告里的 A/B/C 建议码不是一回事。

- 档位按覆盖和通过情况判定
- 覆盖不足时标 `incomplete`，不强行排名
- 媒体底线缺失时单独标“未测/缺失”，不当作开发能力失败

### 2.3 评分来源

- 自动分：任务包内独立 verifier
- 自定义评分：`scoring.py` / `custom`
- 媒体硬性规格：自动；质量分：人工评注
- AI judge：独立旁证，**不改变自动分、通过率和 T1–T5 档位**
- Scorecard：`scorecard` 命令把硬指标、标准维度、AI/human 来源和 quality index 汇总成统一评分卡

## 3. 框架组成

| 模块 | 文件/目录 | 作用 |
|---|---|---|
| 任务包 | `tasks/` | 题面、fixture、rubric、verifier、参考实现 |
| 套件 | `suites/` | 核心/进阶/行业/媒体/hard 组合 |
| 运行器 | `evalkit/runner.py` | run/run-suite、超时、重复、seed、dataset、记录 |
| Agent 适配 | `evalkit/adapters.py` | Codex/Kimi/ZCode/Grok/OpenCode/dryrun/manual |
| 验收 | `evalkit/verifier.py` | 命令式 verifier、结果文件、日志 |
| 评分 | `evalkit/scoring.py` | weighted/count/f1/media/custom |
| 报告 | `evalkit/report.py` | 矩阵、维度分、档位、judge 汇总 |
| Judge | `evalkit/judge.py` | 匿名包、结构化评分、红旗、聚合 |
| Scorecard | `evalkit/scorecard.py`、`configs/dimensions.json` | 硬指标 + 标准维度 + AI 优先 + 人工可选 |
| 隔离 | bwrap / root-hide | 闭卷和交叉污染控制 |
| 文档 | `HARNESS.md`、`JUDGE.md`、`HARNESS` skill | 运行、任务编写、评审 |
| Agent skill | `skills/evalkit/` | 给“评估其他 agent 的 agent”使用 |

## 4. 当前题库

- **38 个任务包**（V1.1 媒体补全新增 C1/C2）
- **22 个套件**
- **13 个 hard 变体**

任务组：

- 核心/进阶：D1、D2、D3、D4、D5、D6、D8、D9、D10、D11、D12、D13、M1、M2、I1、I2、V1、V2
- 专项/行业：X1–X5、FIN1、ADS1、QUANT1、AUTO1、SEC1、WEB1、DATA1
- 热门视觉/交互：P1、P2、P3
- 冒烟：dev-smoke、image-smoke、video-smoke

Hard 套件 `suites/hard.json`：

- X1–X5、WEB1、FIN1、SEC1
- D8、D9、D10、D11、D12

Hard 变体覆盖：

- 并发/幂等/取消重试
- 同秒排序、删除 cursor、严格 cursor
- UTC/上海跨日、重复/单边交易
- 路径遍历、反序列化、IDOR、密钥泄露
- 200k 商品、40 路冷读、缓存跨进程一致性
- 5,000 行列表、8 路同槽并发
- 8/20 路并发取消、40 路并发创建
- 200k 导入、1000+1 原子回滚

## 5. 公平性机制

### 5.1 同条件

- 固定 prompt、fixture、verifier、rubric
- 记录 `input_manifest_sha256`、agent 版本、模型、effort
- `--seed` 固定随机源
- `--dataset hard` 固定变体；run-record 记录 dataset
- `service_error` 不算能力失败
- `invalid_evaluator` 不算候选失败

### 5.2 独立验收

- 不依赖 agent 自己的测试
- 自动检查 API/DB/浏览器/文件/媒体
- 反作弊：数据集规模、额外文件、API 契约、测试弱化、硬编码
- 参考实现 + baseline 校准
- hard 基线明显低分，避免“只换数据”

### 5.3 自动分与 judge 分离

- 自动分决定通过/档位
- judge 分只做实现质量旁证
- judge packet 匿名化候选名
- 结构化 schema、prompt/packet hash、confidence、red flags
- judge 报告和主报告分开，避免评审偏见污染能力分

### 5.4 可复现

每个 run 保留：

- `run-record.json`
- `verification.json`
- `score.json`
- `prompt.md`
- `workspace/`、`output/`
- agent/verifier 日志
- judge packet/scores/review

## 6. 当前能支持的结论

### 可以支持

- 某 agent 在开发类任务上的相对通过率
- 某 agent 在 hard 并发/规模/边界下的稳定性
- 某 agent 的失败模式：API 回归、事务、缓存、权限、报告质量、过度声明
- 同一 agent 在 base vs hard 的差异
- 自动分与 judge 分的差值，提示“自动验收偏宽”
- 媒体硬性规格是否通过（质量仍需人工）

### 不能直接支持

- 绝对智力/绝对能力排名
- 跨模型严格同条件结论（模型不同、effort 不同）
- 未统一重跑的 agent hard 对比
- 长期稳定性（单轮/少轮）
- 成本效率（当前不记录成本）
- 纯自动的媒体质量排名

## 7. 当前证据状态

早期分阶段结果：

| 候选 | 状态 |
|---|---|
| Codex | 18/18 跑完 |
| Grok | 18/18 跑完 |
| ZCode | 18/18 跑完，D3 未过 |
| Kimi | 核心 9/9；进阶被周配额挡住 |
| OpenCode | 流程试点；hard 13 题 |

OpenCode hard 试点：

| 指标 | 结果 |
|---|---|
| 自动分 | 12 题 100，D8 90，X5 80 |
| Judge | 68–84 |
| 主要失败 | D8 并发幂等全部 201；X5 200k 下 p95 21.65ms |
| 主要 judge 发现 | 事务/缓存/数值/跨进程/证据/过度声明 |

这些结果说明：

- 框架能区分 base/hard 和实现质量
- 强 agent 在公开验收下仍容易 100
- judge 是必要的，但不能替代自动验收
- hard 还没覆盖所有 agent

## 8. 不足与优先级

### P0：影响最终结论

1. **四家未在最终框架上统一重跑**
   - 现有 Codex/Grok/ZCode/Kimi 结果来自不同阶段
   - hard 套件只跑了 OpenCode
   - 正式结论前必须冻结配置并统一跑

2. **judge 未校准**
   - 单 judge、单次
   - 没有人工标注集和一致性指标
   - 需要双 judge/人工抽样校准

3. **verifier 质量仍需审计**
   - 已发现 FIN1 语义、WEB1 缓存、SEC1 解析、X2/X4 格式、D10 跨进程等偏差
   - 需要 verifier 单测/mutation testing/held-out 数据

### P1：影响置信度

4. **隔离是场景可选项，不是框架阻塞**
   - 支持 bwrap / root-hide / none；根据候选和环境选择
   - bwrap 网络默认开放，root-hide 不是硬沙盒
   - 报告必须记录隔离模式、残余风险和是否可接受
   - 需要严格闭卷的场景再使用独立 HOME/用户/容器 + 网络策略

5. **统计重复不足**
   - 默认 `repeats=1`
   - 没有置信区间/显著性/任务顺序随机化
   - 性能题受机器负载影响

6. **自动分饱和**
   - 强 agent 在多数 hard 题仍 100
   - 需要更多 held-out 数据集、失败注入、隐藏边界

7. **媒体人工评审未标准化**
   - 需要双人盲评/一致性/争议仲裁

8. **模型漂移/配额**
   - 模型版本、effort、配额会变
   - 必须记录实际模型和日期

### P2：运维与规模化

9. 缺少调度器/看板/自动清理/存储管理
10. 成本未记录（当前需求不要求）
11. 旧 v0.2 结果和文档需要归档/标注

## 9. 正式评测建议流程

1. 冻结任务版本、agent 配置、模型和 effort
2. 跑参考实现和 baseline，确认题目可解且不是白送分
3. 四家统一跑 base + hard，至少 2–3 次重复
4. 同机器/同负载跑性能题，保留环境信息
5. judge 用非候选模型，匿名 packet；人工抽样校准
6. 报告同时给自动分、judge 分、方差、红旗、限制
7. 不直接给单一排名；先给“擅长领域 + 风险 + 档位”

## 10. 常用命令

```bash
# 校验
python3 -m evalkit validate --tasks tasks --suites suites
python3 -m evalkit doctor --config configs/agents.json

# base
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent codex --config configs/agents.json --out runs/codex-core --seed 42 --prune

# hard
python3 -m evalkit run-suite --suite suites/hard.json --tasks tasks \
  --agent codex --config configs/agents.json --out runs/codex-hard \
  --dataset hard --seed 42 --prune

# Scorecard（硬指标 + 维度）
python3 -m evalkit scorecard --run runs/<run_id>

# 报告
python3 -m evalkit report --runs runs --out reports
python3 -m evalkit judge report --runs runs --out reports/ai-review

# 档位
python3 -m evalkit tiers --runs runs --config configs/tiers.json --out reports/tiers
```

## 11. 结论

**V1 是可运行、可复现、可审计的评测基线。**

它已经可以回答：

- 哪个 agent 更擅长开发/修复/性能/安全/架构
- 哪个 agent 在 hard 并发、规模、边界下更稳
- 哪些失败是能力问题，哪些是题面/验收问题
- 自动分和实现质量之间的差距

它还不能直接回答：

- 谁是绝对第一
- 跨模型、跨配置的最终排名
- 长期稳定性和成本效率
- 媒体质量的纯自动排名

因此 V1 适合作为**试点、迭代和正式评测的基础**；正式选型结论还需要补齐 P0 项并统一重跑。当前 65 个单元测试、38 个任务包、28 个套件、13 个 hard 变体，`doctor` 通过。
