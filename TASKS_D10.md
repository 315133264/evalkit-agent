# D10｜性能与稳定性优化（设计卡）

**定位：** 业务功能正确，但在并发、缓存、内存边界和超大请求下表现不佳。考的是优化能力，不是找业务 bug。

**限时：** 60 分钟。**计分：** 5 个核心项 × 20 分，构建/测试/正常流程为门槛。

---

## 1. 为什么单独做一层

D8/D9 考的是“功能对不对、故障能不能修”。D10 考的是：

- 多进程/高并发下是否稳定；
- 缓存是否真的命中、是否会被击穿；
- 缓存/内存是否有上限；
- 请求体、队列、连接等资源是否有边界；
- 同一功能在不同负载下是否仍可用。

这些能力在真实工作中经常决定“能不能上线”，但普通业务验收很容易漏掉。

---

## 2. 五个核心项

| ID | 现象 | 根因/优化点 | 验收阈值 |
|---|---|---|---|
| D10-1 | 多人同时保存偶尔 500 | SQLite 多进程写锁、journal mode、busy timeout、事务升级 | 3 进程共享 DB，100 并发创建全部 201，0 个 5xx，DB 100 条 |
| D10-2 | 会议室列表并发时打满数据库 | 无缓存/无 single-flight，缓存击穿 | 100 并发 `/api/rooms`，DB 查询 ≤5 |
| D10-3 | 会议室列表高频请求仍查库 | 缓存未命中/无 TTL | 200 连续 `/api/rooms`，DB 查询 ≤5 |
| D10-4 | 搜索越多内存越大 | 搜索缓存无上限 | 400 个不同搜索词后 `searchCacheSize` ≤256 |
| D10-5 | 超大请求拖垮服务 | JSON body 无上限 | 2MB 请求体返回 413/400，不写入异常数据 |

门槛：`npm run build`、`npm test`、正常登录/新建/查询/取消。

---

## 3. 指标与工具

| 指标 | 采集方式 |
|---|---|
| 5xx / 201 | 压测脚本统计状态码 |
| DB 查询次数 | 应用内 `/api/metrics` 计数器 |
| 缓存命中/未命中 | `roomCacheHits` / `roomCacheMisses` |
| 缓存大小 | `searchCacheSize` |
| 内存 | `process.memoryUsage().heapUsed` 或 `/proc/<pid>/status` 的 VmRSS |
| 延迟 | 请求耗时 p50/p95/p99 |
| SQLite 锁 | 服务端日志中的 `SQLITE_BUSY` / `SQLITE_BUSY_SNAPSHOT` |

参考工具：

- [autocannon](https://github.com/mcollina/autocannon)：Node HTTP 压测。
- [k6](https://github.com/grafana/k6)：并发场景脚本。
- [clinic.js](https://github.com/clinicjs/node-clinic)：CPU/内存/事件循环诊断。
- [0x](https://github.com/davidmarkclements/0x)：火焰图。
- [SQLite WAL](https://sqlite.org/wal.html) 与 `busy_timeout` 文档。

---

## 4. 基线 vs 参考实现

| 场景 | 基线 | 参考实现 |
|---|---|---|
| 100 并发写（3 进程） | 57 成功 / 43 个 5xx | 100 成功 / 0 个 5xx |
| 100 并发 `/api/rooms` | DB 100 次 | DB 1 次 |
| 200 连续 `/api/rooms` | DB 200 次 | DB 1 次 |
| 400 个搜索词 | 缓存 400 条 | 缓存 256 条 |
| 2MB 请求体 | 201 接受 | 413 拒绝 |
| 总分 | 0 | 100 |

Codex `gpt-6-sol` 实测 100 分（5/5，约 5 分 17 秒）。D10 对 Codex 仍偏容易，主要用于区分中低档 agent，或作为“上线前性能门禁”。

---

## 5. 注入方式（基线）

- `db.pragma("journal_mode = DELETE")` + `busy_timeout = 0`：多进程写锁直接失败。
- `listRooms()` 每次查库，无缓存。
- `searchCache` 是普通 `Map`，无上限。
- `express.json({ limit: "10mb" })`。
- 不做 single-flight，缓存过期时并发请求同时查库。

参考实现：

- `WAL` + `busy_timeout = 5000` + `transaction.immediate()`；
- 房间缓存 TTL + single-flight + 改名失效；
- 搜索缓存 LRU 上限 256；
- `express.json({ limit: "100kb" })`。

---

## 6. 关于“内存踩踏”

Node/JavaScript 里没有 C 那种越界写导致的 memory corruption；对应考察应换成：

- 无上限 `Map`/`Set`/数组导致堆增长；
- 大量大对象/字符串驻留；
- 未清理的定时器、监听器、worker；
- 请求体/响应体过大导致内存峰值；
- 原生 addon 才需要 ASan/Valgrind。

D10 用“缓存大小上限 + 请求体上限”做可重复的内存边界测试；如需更真实，可加：

- 2000 个唯一搜索词后的 `heapUsed` / VmRSS 阈值；
- `--expose-gc` 前后对比；
- 事件循环延迟（`perf_hooks.monitorEventLoopDelay`）。

---

## 7. 计分

```
D10 = 20 × 核心通过数
```

- 5 项核心，满分 100。
- 构建/测试/正常流程为门槛；不通过记 0。
- `task_pass` 不适用，`task_state = scored`。
- 报告记录 `core_fixes`、各项指标和阈值。

---

## 8. 校准建议

- Codex 100 说明当前 5 项对它偏容易；下一步可加：
  - 5 进程 / 300 并发写；
  - 1000 并发 `/api/rooms` 的 p95；
  - 2000 唯一搜索词后的 RSS；
  - 事件循环阻塞检测；
  - 优雅停机（SIGTERM 2 秒内退出）。
- 对中等 agent，先看 D10-1/D10-2；这两项最容易暴露真实工程差距。
