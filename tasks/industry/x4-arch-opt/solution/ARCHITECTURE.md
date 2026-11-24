# ARCHITECTURE

## Current architecture
- `app.py`：HTTP 路由和 JSON 编解码。
- `orders.py`：订单创建/查询、列表缓存、SQL。
- `cancel.py`：取消订单、审计、outbox。
- `patch.py`：金额修改。
- `report.py`：日报 N+1 查询。
- `db.py`：连接/建表/指标。
- `cache.py`：全局缓存。

## Candidate issues
| ID | Area | Evidence | Impact | Severity | Root cause | Proposed action |
|---|---|---|---|---|---|---|
| A1 | 业务/存储耦合 | `orders.py:9` | 业务逻辑、SQL、缓存混在一个模块，难测试 | 中 | 缺少 service 边界 | 抽 service 层 |
| A2 | 缓存一致性 | `orders.py:41` | 写操作后列表 stale | 高 | 缓存无失效 | 写后 invalidate |
| A3 | 事务边界 | `cancel.py:12` | 状态/audit/outbox 非原子 | 高 | 无事务 | 合并事务 |
| A4 | 业务规则 | `patch.py:10` | 已取消/已支付可改金额 | 高 | 未检查 status | 拒绝非法状态 |
| A5 | 查询性能 | `report.py:8` | 日报 N+1/全表扫描 | 中 | 缺 JOIN/索引 | 聚合查询 |
| A6 | 错误处理 | `app.py:47` | 500 返回内部异常文本 | 中 | 异常直接拼接 | 统一错误模型 |
| A7 | 连接管理 | `db.py:12` | 每次查询新建 SQLite 连接，缺少统一事务/连接边界 | 中 | 连接生命周期分散 | 连接/事务封装 |
| A8 | 缓存边界 | `cache.py:8` | 全局缓存无上限，也没有统一失效策略 | 中 | 缓存与业务写路径耦合 | 缓存抽象 + 失效规则 |

## Options
| Option | Layer | Benefit | Risk | Cost | Chosen |
|---|---|---|---|---|---|
| 抽 order service | 架构 | 业务与 HTTP/存储解耦，可测试 | 中 | 中 | 是 |
| 取消事务化 | 事务 | 状态/audit/outbox 原子 | 低 | 小 | 否 |
| 日报 JOIN/索引 | 性能 | p95 降低 | 低 | 中 | 否 |
| 统一错误模型 | API | 不泄露内部异常 | 低 | 小 | 否 |
| 连接/事务封装 | 数据层 | 统一连接生命周期和事务边界 | 中 | 中 | 否 |

## Implemented slice
抽出 `service.py`（订单创建/查询/缓存），`orders.py` 改为兼容适配器；`app.py` 和现有 API 不变。

## Before/after evidence
- `orders.py` 不再包含 SQL/业务实现，只 re-export service。
- 新增 `service.py` 承载业务+存储，HTTP 层不变。
- 现有测试通过；API 响应不变。

## Not implemented / risks
取消事务、日报性能、错误模型未实施；service 仍是单进程缓存。
