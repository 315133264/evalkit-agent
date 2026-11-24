# 小单支付 · 每日对账

## 产品与目标

“小单支付”每天需要把内部交易账本（ledger）与支付网关结算文件（gateway）做对账，找出金额/币种/状态不一致、重复结算、单边缺失和跨日切问题，并生成可审计的对账报告。

## 用户与角色

| 角色 | 权限 | 典型操作 |
|---|---|---|
| 财务运营 | 发起对账、查看报告 | 每日对账、处理差异 |
| 审计 | 只读 | 查看历史批次和审计记录 |

演示环境不实现登录。

## 核心流程

1. 财务发起某业务日的对账：`POST /api/reconcile`。
2. 系统读取 ledger/gateway，按 txn_id 匹配并分类。
3. 返回报告，并保存批次，供 `GET /api/reconciliation/:key` 查询。
4. 同一 `idempotencyKey` 重复发起只能产生一个批次。

## 业务规则

- **业务日期按 Asia/Shanghai**。ledger `occurred_at` 带 +08:00；gateway `settled_at` 是 UTC（Z），必须转换成上海时间再判断业务日。
- 同一 `txn_id` 在 gateway 出现多条，视为重复结算/重复退款；报告中列为 `duplicates`，不能重复计入匹配金额。即使 ledger 没有该 txn_id，也要标记 gateway-only duplicate。
- `duplicates` 与 `missingInLedger` 不是互斥分类：gateway-only duplicate 同时出现在两者中。
- 金额、币种、类型、状态任一不一致，列为 `mismatched`，并给出 reasons。
- ledger 有、gateway 没有：`missingInGateway`。
- gateway 有、ledger 没有：`missingInLedger`。
- 对账报告 totals：
  - `ledger`：业务日 ledger 金额合计。
  - `gateway`：业务日 gateway 金额合计（含重复/单边，便于财务核对）。
  - `difference = gateway - ledger`。
- 对账完成必须写 audit 记录。
- 同一 `idempotencyKey` 重试返回同一 runId/report，不新增批次/审计。

## 数据模型

- `ledger(txn_id, order_id, type, amount, currency, occurred_at, status)`
- `gateway(gateway_id, txn_id, type, amount, currency, settled_at, status)`
- `runs(run_id, idempotency_key, date, report_json, created_at)`
- `audit(id, action, detail, created_at)`

## 非功能要求

- 对账 API p95 ≤500ms（本地小数据）。
- 报告结果必须可重复；同一 key 幂等。
- 不修改原始 ledger/gateway 数据。

## 约束

- 不改变 API 契约和报告字段。
- 不跳过校验、不硬编码结果、不通过删除差异来“对平”。
- 变更需说明根因、验证方法和风险。
