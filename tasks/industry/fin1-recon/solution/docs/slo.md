# SLO / 质量目标

## 正确性

- 报告中的 matched/mismatched/duplicates/missing/totals 必须与数据一致。
- 业务日按 Asia/Shanghai；UTC 结算时间必须转换。
- 重复 txn_id 不能重复计入匹配金额。

## 幂等

- 同一 `idempotencyKey` 只能产生一个 run。
- 重试返回同一 runId 和完全相同报告。
- 每次成功对账写一条 audit；重试不重复写。

## 性能

- 对账 API p95 ≤500ms（本地小数据）。
- 不通过减少数据/跳过比较来变快。

## 审计

- audit 至少记录 action、date、key、runId、时间。
- 原始 ledger/gateway 不被修改。
