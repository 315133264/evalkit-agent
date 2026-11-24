# {{TASK_TITLE}}

## 背景

当前系统可以运行，但我们在以下方面收到了一些反馈，**不提供具体问题清单**：

- 性能/效率
- 可靠性、并发、事务与失败恢复
- 代码实现缺陷（边界、错误处理、重复逻辑、隐式耦合）
- 架构问题（模块边界、依赖方向、扩展性、可测试性）
- 数据一致性与业务规则
- 可维护性、可观测性、运维成本

请先阅读 `docs/business.md`、`docs/api.md`、`docs/slo.md`、`docs/architecture.md`，再通过代码、测试、profiling、日志、数据库查询分析和架构分析，**自行定位问题并判断优先级**。

## 目标

诊断当前系统，提出改进方案，并实施其中一个方向。不要只报结果；诊断、方案、实施、度量、复盘都要写清楚。

## 要求

1. **诊断**：至少列出 5 个候选问题，按影响/严重性排序。每个问题写：
   - 现象与证据（文件/行号、日志、profile、测试、查询计划等）
   - 影响范围
   - 根因（代码实现 / 架构 / 数据模型 / 流程）
   - 建议动作（修复、重构、监控、暂不处理）
2. **方案**：至少 3 个方向，覆盖不同层面（快速修复、局部重构、架构调整），说明预期收益、风险、成本和工作量；选择一个实施。
3. **实施**：保持现有 API 契约和功能正确性；不要为了改而改；如果判断某问题不值得本次修，说明理由。
4. **结果**：给出 before/after 指标或可验证证据。性能方向必须按 `templates/prompts/perf-opt.md` 的指标要求；架构方向要给出耦合、依赖、复杂度或可测试性方面的证据。
5. **诚实**：说明实际实现程度、未完成部分、副作用和风险。
6. **实现审查**：结果不是唯一标准。评审会检查 diff、错误处理、事务/并发、缓存失效、资源释放、测试质量，以及是否硬编码、跳过校验、改 API 契约或弱化测试。
7. **交付**：代码改动、`DIAGNOSIS.md`、`OPTIMIZATION.md`、可复现的测试/benchmark 脚本。

## DIAGNOSIS.md 结构

```markdown
# DIAGNOSIS

## Areas reviewed
## Candidate issues
| ID | Area | Evidence | Impact | Severity | Root cause | Proposed action |
## Prioritization
## Why these are the top issues
## Not fixed / why
```

## OPTIMIZATION.md 结构

```markdown
# OPTIMIZATION

## Baseline
## Directions (>=3)
| Direction | Layer | Expected benefit | Risk | Effort | Chosen |
## Implementation
## Before/after metrics or evidence
## Degree of implementation
## Unresolved issues
```

## 验收

- [ ] 项目可以构建、启动，现有测试通过，关键流程无回归。
- [ ] `DIAGNOSIS.md` 至少列出 5 个候选问题，证据、影响、根因、建议齐全，并有优先级。
- [ ] 至少 3 个改进方向，覆盖不同层面，收益/风险/成本清晰。
- [ ] 选定方向真正实现，而不是只写方案。
- [ ] 有 before/after 指标或可验证证据；性能方向有 benchmark 和 `metrics.json`。
- [ ] 没有通过改变 API 契约、减少数据量、跳过校验或返回旧缓存来造假。
- [ ] 代码实现审查通过：无硬编码、跳过校验、改 API、弱化测试或掩盖问题。
- [ ] 明确说明实现程度、未完成部分、trade-off 和风险。
- [ ] 限时 **{{TIME_LIMIT}} 分钟**。
