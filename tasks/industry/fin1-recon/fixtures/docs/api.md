# API 契约

## GET /api/health

`{ "ok": true }`

## POST /api/reconcile

Body：

```json
{ "date": "2026-11-16", "idempotencyKey": "daily-1" }
```

响应：`201`（新批次）或 `200`（幂等重试），body 为报告：

```json
{
  "runId": "...",
  "date": "2026-11-16",
  "matched": 2,
  "mismatched": [{"txnId": "txn-4", "reasons": ["amount"]}],
  "duplicates": ["txn-3"],
  "missingInGateway": ["txn-6"],
  "missingInLedger": ["txn-8"],
  "totals": {"ledger": 6500, "gateway": 7000, "difference": 500}
}
```

## GET /api/reconciliation/:key

按 `idempotencyKey` 返回报告；`404` 不存在。

## 兼容性

不改变路径、请求字段、报告字段；可以增加字段，但不能删除/重命名现有字段。
