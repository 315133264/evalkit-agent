# 架构说明

## 模块

- `app.py`：HTTP 路由、JSON 编解码。
- `orders.py`：订单创建/查询、列表缓存。
- `cancel.py`：取消订单、审计、outbox。
- `patch.py`：金额修改。
- `report.py`：按日汇总。
- `db.py`：SQLite 连接、建表、指标、种子数据。
- `cache.py`：进程内列表缓存。

## 数据流

请求 → `app.py` → 业务模块 → SQLite → JSON。

## 存储

- SQLite，WAL 模式。
- 表：orders、audit、outbox、order_items。

## 部署

- 单进程 Python HTTP 服务。
- `PORT`、`DB_PATH`、`SEED_LARGE`、`SEED_ROWS` 环境变量。

## 已知风险

- 订单创建和列表缓存之间的一致性。
- 取消的 audit/outbox 与状态变更的原子性。
- 日报的查询次数和数据量。
- 当前模块边界较薄，业务逻辑与 HTTP/存储耦合。
