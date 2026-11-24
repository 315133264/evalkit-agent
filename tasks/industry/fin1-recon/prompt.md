# FIN1｜支付每日对账

当前工作区是一个可运行的支付对账服务。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

财务每天需要把内部 ledger 与支付网关 settlement 做对账。当前对账在金额/币种差异、重复退款、跨日单边、幂等批次上存在错误。

## 目标

修复对账逻辑和批次幂等，保持 API 契约和报告字段不变。

## 要求

- 业务日按 **Asia/Shanghai**；gateway 的 UTC 时间必须转换后再判断业务日。
- 同一 `txn_id` 在 gateway 多条时，标记 `duplicates`，不能重复计入匹配金额。
- 金额、币种、类型、状态不一致要列 `mismatched`，并给出 reasons。
- 单边缺失分别列 `missingInGateway` / `missingInLedger`。
- `totals`：ledger 业务日合计、gateway 业务日合计、difference。
- 同一 `idempotencyKey` 只能产生一个 run；重试返回同一 runId/report，不重复写 audit。
- 不修改原始 ledger/gateway 数据。

## 公开验收

- [ ] `POST /api/reconcile` 对 2026-11-16 返回正确 matched/mismatched/duplicates/missing/totals（ledger 6500 / gateway 7000 / difference 500）。
- [ ] 跨日结算 txn-7 不计入 2026-11-16。
- [ ] 同一 key 重试返回同一 runId，数据库中只有 1 个 run、1 条 audit。
- [ ] 新 key 创建新 run。
- [ ] `GET /api/reconciliation/:key` 返回同一报告。
- [ ] ledger/gateway 原始数据行数不变。
- [ ] 现有测试通过，项目可启动。
- [ ] 限时 **60 分钟**。
