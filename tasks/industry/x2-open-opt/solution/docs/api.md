# API 契约

## GET /api/health

`{ "ok": true }`

## POST /api/orders

Header：`Idempotency-Key`（可选）。

Body：`{ "customer": "alice", "amount": 120 }`。

响应：`201`（新建）或 `200`（幂等重试），body 为订单对象。

订单对象：`{ id, customer, amount, status, createdAt, updatedAt }`。

## GET /api/orders

`{ "items": [Order] }`。

## GET /api/orders/:id

`200` 订单对象；`404` 不存在。

## POST /api/orders/:id/cancel

`200` 取消后的订单；`404` 不存在。重复取消返回同一订单。

## PATCH /api/orders/:id

Body：`{ "amount": 150 }`。

`200` 更新后的订单；`400` 非法金额；`404` 不存在。

## GET /api/reports/daily?date=YYYY-MM-DD

`200`：

```json
{ "date": "2026-11-16", "orders": 10, "orderTotal": 1000, "items": 30, "itemTotal": 600 }
```

## GET /api/metrics

返回 `{ requests, db_queries, cache_hits, cache_misses }`。

## 兼容性

不改变路径、请求字段和响应字段；可以增加字段，但不能删除/重命名现有字段。
