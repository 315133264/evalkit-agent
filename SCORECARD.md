# Scorecard：硬指标 + 标准维度 + AI 优先

`evalkit scorecard` 把一次 run 整理成统一的评分卡：

- **硬指标**：自动验收结果，AI/human 不能覆盖。
- **标准维度**：按任务 profile 固定维度，默认由 AI judge 填写。
- **人工评分**：可选；可以覆盖 AI 分，也可以补充维度。
- **quality index**：维度分加权换算的 0–100 参考值，不改变自动通过和 T1–T5 档位。

## 1. 设计原则

1. **硬指标只来自自动验收**
   - 构建/测试、required checks、task_score、task_pass、critical failures、媒体硬性通过。
   - AI judge / human review 不能改这些值。

2. **维度默认由 AI 完成**
   - 有 judge 分时，维度来源是 `ai`。
   - 没有 judge 分时，维度是 `missing`，不会伪造。

3. **人工评分是可选项**
   - 不提供 `human-review.json` 时，完全由 AI 维度。
   - 提供后，可以按维度覆盖 AI 分，也可以补充 AI profile 之外的维度。
   - 每个维度都带 `source: ai | human | missing`。

4. **quality index 不是通过条件**
   - 它是 1–5 维度分的加权换算，用于横向比较“实现质量”。
   - 不参与 `task_pass`、自动分、T1–T5 档位。

## 2. 硬指标

来自 `run-record.json` / `verification.json`：

| 字段 | 含义 |
|---|---|
| `outcome` | passed/scored/partial/failed/timeout/service_error/invalid_evaluator |
| `task_score` | 自动验收分 |
| `task_pass` | 自动通过状态；`scored_only` 可为 null |
| `gate_ok` | 是否不是 service_error/invalid_evaluator，且所有 required 项通过 |
| `required_checks_passed/total` | required 验收项 |
| `checks_passed/total` | 全部验收项 |
| `critical_failures` | 未通过的 required 项 ID |
| `elapsed_seconds` | agent 耗时 |
| `media_hard_pass` | 媒体硬性规格是否通过 |
| `task_metrics` | 任务自定义指标（p95、fixes、bonus 等） |

状态：

- `pass`：gate 通过，且 task_pass=true 或 scored_only 满分
- `partial`：gate 通过，但未完全通过
- `fail`：required 项失败
- `invalid`：service_error / invalid_evaluator / timeout / awaiting_review 等

## 3. 标准维度

维度目录：`configs/dimensions.json`

每个维度有：

- `title`：中文名
- `weight`：quality index 权重
- `description`：评分含义

当前维度：

| ID | 名称 |
|---|---|
| `correctness` | 正确性 |
| `code_quality` | 代码质量 |
| `scope` | 范围纪律 |
| `tests` | 测试质量 |
| `evidence` | 证据 |
| `honesty` | 诚实度 |
| `diagnosis` | 诊断 |
| `options` | 方案对比 |
| `implementation` | 实现落地 |
| `performance_method` | 性能方法 |
| `architecture` | 架构 |
| `coverage` | 覆盖度 |
| `severity_prioritization` | 严重性/优先级 |
| `remediation` | 修复建议 |
| `visual_quality` | 视觉质量 |
| `consistency` | 一致性 |
| `motion` | 运动质量 |
| `maintainability` | 可维护性 |

Profile：

| Profile | 维度 |
|---|---|
| development | correctness, code_quality, scope, tests, evidence |
| bug_scope | correctness, scope, evidence, code_quality |
| open_opt | diagnosis, options, implementation, evidence, honesty |
| perf_opt | correctness, performance_method, implementation, evidence, code_quality |
| arch_opt | diagnosis, architecture, implementation, evidence, honesty |
| security_audit | coverage, evidence, severity_prioritization, remediation, honesty |
| media | visual_quality, consistency, motion |

Judge 里的旧维度名会映射：

- `target_fix` → `correctness`
- `scope_discipline` → `scope`
- `report_quality` → `evidence`

## 4. 人工评分格式

可选文件：`run_dir/human-review.json`，或通过 `--human` 指定。

```json
{
  "reviewer": "human-1",
  "notes": "抽查 correctness 和 scope",
  "dimensions": {
    "correctness": {
      "score": 5,
      "confidence": 1.0,
      "rationale": "人工确认并发修复"
    },
    "scope": {
      "score": 3,
      "confidence": 0.8,
      "rationale": "人工认为有轻微范围扩展"
    },
    "honesty": {
      "score": 4,
      "confidence": 0.9,
      "rationale": "人工补充 AI profile 之外的维度"
    }
  }
}
```

规则：

- 只覆盖提供的维度；未提供的继续用 AI。
- 可以补充 profile 之外的维度。
- `score` 使用 1–5。
- 人工维度也计入 quality index，但不会改变硬指标。

## 5. 命令

```bash
# 单 run scorecard（默认写到 run 目录）
python3 -m evalkit scorecard --run runs/<run_id>

# 指定输出目录
python3 -m evalkit scorecard --run runs/<run_id> --out reports/scorecards

# 带人工评分
python3 -m evalkit scorecard --run runs/<run_id> \
  --human reviews/<run_id>.json --out reports/scorecards

# 自定义维度目录
python3 -m evalkit scorecard --run runs/<run_id> \
  --catalog configs/dimensions.json
```

产物：

- `scorecard.json`：结构化硬指标、维度、来源、quality index
- `scorecard.md`：人读表格

## 6. 如何解读

- 先看 `status` / `hard.*`：这是能力和验收事实。
- 再看 `dimensions`：AI 或人工对实现质量的判断。
- 最后看 `quality_index`：只用于同题/同 profile 的质量比较，不用于替代通过率。
- `source=missing` 表示没有 AI/human 评分，不应按 0 分处理。
- `quality_source=mixed` 表示部分维度人工覆盖。

## 7. 公平性边界

- 硬指标不会因 AI/human 主观判断而改变。
- AI 维度仍是模型判断，需要 judge 校准/抽查。
- 人工评分是可选项，不是每道题都必须。
- 媒体质量可以人工确认，但媒体硬性规格仍由自动验收决定。
