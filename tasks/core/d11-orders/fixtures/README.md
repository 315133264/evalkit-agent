# 小单 · 订单 / 库存 / 退款服务

这是一个多模块 Node.js + TypeScript 后端。模块在 `src/modules/`：

- `orders`：订单创建、支付、取消、查询。
- `inventory`：SKU 库存预留与释放。
- `billing`：退款。
- `audit`：审计事件和 outbox。

## 运行

```bash
npm ci
npm run build
npm start
```

环境变量：`PORT`（默认 4320）、`DB_PATH`（默认 `data/orders.db`）。

## API

- `GET /api/health`
- `GET /api/inventory/:sku` → `{ sku, name, stock, reserved, available, price }`
- `POST /api/orders` body `{ "items": [{ "sku": "SKU-A", "qty": 2 }] }` → 201 订单；库存不足 409。
- `POST /api/orders/:id/pay` → 支付订单。
- `POST /api/orders/:id/cancel` → 取消订单；未支付释放库存，已支付释放库存并退款。
- `GET /api/orders/:id` → 订单、明细、退款。
- `GET /api/orders?limit=50` → 最近订单。
- `GET /api/audit?limit=20&cursor=<seq>` → 审计分页。

## 初始 SKU

| SKU | 名称 | 库存 | 单价 |
|---|---|---:|---:|
| SKU-A | 手冲咖啡豆 | 10 | 100 |
| SKU-B | 陶瓷杯 | 5 | 200 |

价格和库存以数据库为准，订单金额按分（整数）计算。
