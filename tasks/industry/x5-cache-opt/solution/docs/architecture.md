# 架构说明

## 模块

- `src/server.ts`：Express HTTP、SQLite 访问、指标。
- `bench/bench.mjs`：本地压测脚本。

## 数据流

请求 → Express → SQLite `products` → JSON 响应。

## 存储

- SQLite，WAL 模式。
- 单表 `products`，10 万行。
- 当前没有缓存层。

## 部署

- 单进程 Node/TypeScript 服务。
- 端口由 `PORT` 控制，DB 路径由 `DB_PATH` 控制。

## 已知风险

- 目录读取是主要流量。
- 更新后的一致性和缓存失效需要重点检查。
- 高并发下不能出现重复查询风暴或 5xx。
