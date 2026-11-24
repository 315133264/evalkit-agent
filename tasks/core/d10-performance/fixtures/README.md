# 小会 · 性能与稳定性基线

功能完整、`npm test` 通过的团队预约系统。最近在压测和线上观察到一些性能/稳定性问题，需要优化，不改变功能和 API 契约。

## 运行

```bash
npm ci
npm run build
npm start
# http://127.0.0.1:4310
npm test
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 测试账号

`alice` / `bob` / `admin`，密码均为 `password`。

## 观察到的现象

1. 多人同时保存预约时，偶尔出现 500。
2. 会议室列表被高频请求时，每次都查数据库，缓存命中率很低。
3. 搜索次数越多，进程内存/缓存持续增长。
4. 超大请求体可能拖垮服务或写入异常数据。
5. 高并发下响应时间抖动明显。

## 已有接口

与 D9 复杂版一致，另有管理端性能指标：

- `GET /api/metrics`（管理员）→ `{ dbQueries, roomCacheHits, roomCacheMisses, searchCacheSize }`
- `POST /api/metrics/reset`（管理员）→ 清空指标和缓存

业务接口：登录、会议室、预约创建/查询/取消、审计、通知、搜索、分页，详见 D9 的 README 约定。

## 要求

- 优化并发写入、缓存、内存边界和请求体大小。
- 不改变现有功能、API 契约和权限模型。
- 不删除或弱化校验。
- `npm run build`、`npm test`、正常流程必须通过。
- 不能靠“关掉功能”或“清空数据库”通过。

## 提示

- SQLite 多进程写入需要合适的 journal mode、busy timeout 和重试策略。
- 会议室列表适合加缓存，但要注意失效和并发击穿。
- 搜索缓存要有上限，不能无限增长。
- JSON 请求体需要合理上限。
