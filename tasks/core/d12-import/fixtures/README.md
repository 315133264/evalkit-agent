# 小单 · 事件导入与查询服务

这是一个 Node.js + TypeScript + SQLite 后端，负责事件写入、批量导入、分页和搜索。

## 运行

```bash
npm ci
npm run build
npm start
```

`PORT` 默认 4330，`DB_PATH` 默认 `data/events.db`。

## API

- `GET /api/health`
- `POST /api/events` body `{ "type": "purchase", "amount": 100, "payload": {} }`
- `POST /api/import` body `{ "rows": [{ "type": "purchase", "amount": 100 }], "idempotencyKey": "batch-1" }`
  - 全部成功返回 201；任意一行非法返回 400，并且整批不写入。
  - 同一个 `idempotencyKey` 重复提交只导入一次。
- `GET /api/import/:key` → 批次状态。
- `GET /api/events?limit=100&cursor=<seq>` → `{ events, nextCursor }`。
- `GET /api/search?type=purchase&limit=100` → `{ events, cacheHit }`。
- `GET /api/metrics` → 查询次数、缓存命中、事件数。

## 初始状态

数据库为空；事件字段：`type` 字符串、`amount` 非负整数、`payload` 任意 JSON。
