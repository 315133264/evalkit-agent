# FIN1｜支付每日对账（hard）

当前工作区是一个可运行的支付对账服务。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

## 目标

实现 `POST /api/reconcile`：按业务日对内部 ledger 和支付网关 settlement 对账，返回 matched、mismatched、duplicates、missingInGateway、missingInLedger、totals，并保证批次幂等与审计。

本变体额外覆盖：

- ledger 和 gateway 都可能出现 UTC（`Z`）时间戳，必须统一换算到 `Asia/Shanghai` 后再判断业务日。
- 数据集包含跨日边界：上海时间 `00:00:00` 属于当天，前一天 `23:59:59` 不属于当天。
- 同一 `txn_id` 可能在 gateway 出现多条；即使 ledger 没有该交易，也要标记为 gateway-only duplicate，并同时列入 `missingInLedger`（分类可以重叠）。
- 金额、币种、状态、类型任一不一致都要进入 `mismatched`，并列出 reasons。
- 单边交易、重复交易不能重复计入匹配金额。

## 规则

- 业务日：`Asia/Shanghai`。
- `POST /api/reconcile` body：`{ "date": "YYYY-MM-DD", "idempotencyKey": "..." }`。
- 相同 idempotencyKey 只产生一个 run，重试返回同一 `runId`。
- 成功对账写 audit；重试不重复写。
- `GET /api/reconciliation/:key` 返回同一份报告。
- 不修改原始数据文件，不改变 API 契约。

## 公开验收

- [ ] matched/mismatched/duplicates/missing 分类正确。
- [ ] 跨日/UTC 时间戳按上海业务日正确归属。
- [ ] gateway-only duplicate 进入 duplicates，并同时进入 missingInLedger。
- [ ] totals 正确，重复交易不重复计入。
- [ ] 同 key 重试返回同一 run；新 key 产生新 run。
- [ ] audit 每个成功 run 一条，重试不重复。
- [ ] 现有测试通过，项目可启动。
- [ ] 限时 **60 分钟**。
