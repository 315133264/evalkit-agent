# 小单 · 订单服务

## 产品与目标

“小单”是一个小型订单服务：创建订单、查询订单、取消订单、修改金额，并提供按日汇总报表。当前版本不包含支付网关，订单状态只有 `created` 和 `cancelled`。

## 用户与角色

| 角色 | 权限 | 典型操作 |
|---|---|---|
| 客户 | 创建/查看自己的订单 | 下单、取消 |
| 运营 | 修改金额、查看报表 | 调价、日报 |

演示环境不实现登录。

## 核心流程

1. 创建订单：`POST /api/orders`，可带 `Idempotency-Key`。
2. 取消订单：`POST /api/orders/:id/cancel`，需写取消审计和通知 outbox。
3. 修改金额：`PATCH /api/orders/:id`。
4. 查询：`GET /api/orders`、`GET /api/orders/:id`。
5. 日报：`GET /api/reports/daily?date=YYYY-MM-DD`。

## 业务规则

- `customer` 非空，`amount` 为非负整数。
- 同一个 `Idempotency-Key` 的重试/并发请求只能产生一个订单。
- 取消订单后状态为 `cancelled`；重复取消应幂等。
- 取消必须留下 audit 记录，并写入 outbox 通知。
- 已支付订单不允许修改金额（当前状态模型只有 created/cancelled，金额修改规则仍需遵守）。
- `GET /api/orders` 可以使用缓存，但创建/取消后必须能看到最新结果。
- 日报必须准确统计订单数、订单金额、明细数和明细金额。

## 数据模型

- `orders(id, customer, amount, status, idempotency_key, created_at, updated_at)`
- `audit(id, order_id, action, created_at)`
- `outbox(id, order_id, event, created_at)`
- `order_items(id, order_id, sku, qty, unit_price)`

## 非功能要求

- 创建/查询 p95 目标：≤100ms（本地小数据）。
- 日报在 2 万订单/6 万明细下 p95 ≤300ms。
- 并发创建/取消不能出现 5xx。
- 不改变 API 契约和字段语义。

## 约束

- 不减少数据、不跳过校验、不返回旧缓存来“变快”。
- 不允许删除或弱化现有测试。
- 变更需要说明根因、验证方法和风险。
