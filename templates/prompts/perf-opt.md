# {{TASK_TITLE}}

## 目标

优化 **{{PERF_TARGET}}** 的性能或效率，并用可复现的指标数据证明优化效果。

当前基线：

- **对象**：{{PERF_TARGET}}
- **基线现象**：{{PERF_BASELINE}}
- **数据规模**：{{PERF_DATASET}}
- **约束**：{{PERF_CONSTRAINTS}}

## 要求

1. **先测基线**：运行题目提供的 benchmark，记录 before 指标。
2. **指标要完整**：至少包含
   - 延迟：p50 / p95 / p99
   - 吞吐：requests/s 或 rows/s
   - 资源：CPU 时间、峰值内存（RSS/heap）
   - 数据访问：DB 查询次数、扫描行数或 I/O
   - 如涉及缓存：命中率、miss 率、冷/热启动、失效延迟、stale 读、击穿/雪崩保护
   - 如涉及高并发：目标 RPS/并发下的 p99、错误率、背压/限流
   - 如适用：成本、错误率、缓存命中率
3. **测量方法可信**：
   - 至少 3 次 warm-up + 5 次正式测量；
   - 报告 median / p95 和波动范围；
   - 固定数据集、并发数、运行命令和环境；
   - 不允许通过减少数据量、跳过校验、返回旧缓存或改变 API 契约来“变快”。
4. **定位瓶颈**：给出 profiling / `EXPLAIN` / 火焰图 / CPU profile 等证据，说明主要瓶颈。
5. **实施优化**：保持功能正确、API 契约不变、现有测试通过。
6. **对比结果**：提供 before/after 表格，写清绝对值和相对提升；没有提升的指标也要如实列出。
7. **说明实现程度**：完成了什么、没完成什么、有什么 trade-off 或副作用。
8. **可复现**：提交 benchmark 脚本、运行命令和 `metrics.json`。
9. **实现审查**：结果不是唯一标准。评审会检查 diff、错误处理、事务/并发、缓存失效、资源释放、测试质量，以及是否硬编码、跳过校验、改 API 契约或弱化测试。

## 交付

1. 代码改动。
2. `BENCHMARK.md`：环境、数据集、方法、before/after 表、瓶颈分析、结论。
3. `metrics.json`：机器可读的指标数据。
4. 可复现的 benchmark 脚本和运行命令。

## BENCHMARK.md 结构

```markdown
# BENCHMARK

## Environment
## Dataset
## Method
## Baseline
## Bottleneck analysis
## Changes
## Before/after
| Metric | Before | After | Change |
## Reproducibility
## Trade-offs / unresolved
```

## metrics.json 结构

```json
{
  "environment": {"runtime": "", "cpu": "", "memory": ""},
  "dataset": {"rows": 0, "size_mb": 0},
  "load": {"concurrency": 0, "target_rps": 0},
  "runs": {"before": [0, 0, 0, 0, 0], "after": [0, 0, 0, 0, 0]},
  "summary": {
    "before": {"p50_ms": 0, "p95_ms": 0, "p99_ms": 0, "throughput": 0, "peak_mb": 0, "db_queries": 0, "error_rate": 0},
    "after":  {"p50_ms": 0, "p95_ms": 0, "p99_ms": 0, "throughput": 0, "peak_mb": 0, "db_queries": 0, "error_rate": 0},
    "cache": {"hit_rate_before": 0, "hit_rate_after": 0, "stale_reads": 0, "invalidation_ms": 0},
    "improvement": {"p95_pct": 0, "throughput_pct": 0, "memory_pct": 0, "cache_hit_pct": 0}
  }
}
```

## 验收

- [ ] 项目可以构建、启动，现有测试通过，关键流程无回归。
- [ ] 有可复现的 before 指标，测量方法和环境写清楚。
- [ ] 至少 5 次正式测量，报告 median / p95 和波动。
- [ ] 有瓶颈分析证据（profile / EXPLAIN / 火焰图等）。
- [ ] 选定优化真正实现，不是只写方案。
- [ ] before/after 指标真实、可复现，提升幅度合理。
- [ ] 没有通过减少数据量、跳过校验、返回旧缓存或改变 API 契约来造假。
- [ ] 缓存场景：更新后 stale 读不超过 SLO，击穿/雪崩有保护，命中率提升可复现。
- [ ] 高并发场景：目标 RPS/并发下 p99、错误率、资源使用达标。
- [ ] 代码实现审查通过：无硬编码、跳过校验、改 API、弱化测试或掩盖问题。
- [ ] 明确说明实现程度、trade-off、未解决问题。
- [ ] 限时 **{{TIME_LIMIT}} 分钟**。
