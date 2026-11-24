# 小单 · 旧订单系统

一个历史遗留的订单服务。数据保存在 SQLite 的 `legacy_orders` / `legacy_events` 表，API 返回旧格式。

## 运行

```bash
npm ci
npm run build
npm start
npm run migrate
npm run migrate:rollback
```

`PORT` 默认 4340，`DB_PATH` 默认 `data/legacy.db`。

## API

- `GET /api/health`
- `GET /api/orders`
- `GET /api/orders/:id` → `{ id, customer, status, total, items, createdAt }`
- `POST /api/orders` body `{ "customer": "...", "items": [{ "sku", "name", "qty", "unitPrice" }] }`
- `POST /api/orders/:id/cancel`

## 迁移目标

新增 `orders`、`order_items`、`order_events` 规范化表；旧 API 必须保持兼容。迁移需可重复执行、可回滚，新订单和取消操作应同时写入新旧结构。
