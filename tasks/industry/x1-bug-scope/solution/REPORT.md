# REPORT

## Target bug
同一个 `Idempotency-Key` 的并发创建请求会生成多条订单。

## Root cause
`src/orders.py`（原 `orders.py`）采用 check-then-insert：先 `SELECT` 查 idempotency key，再 `INSERT`，两步不在同一事务中，也没有唯一约束。并发请求都能通过检查，随后各自插入。

## Changes
- `db.py`：为 `orders.idempotency_key` 增加部分唯一索引。
- `orders.py`：用 `BEGIN IMMEDIATE` 事务包住查重和插入；唯一冲突时回滚并返回已有订单。

## Verification
- 20 并发同 key 只产生 1 条订单。
- 顺序重试返回同一订单；新 key 创建新订单。
- 现有 `python3 -m unittest discover -s tests` 通过。

## Related issues (not fixed)
| ID | File/line | Evidence | Impact | Severity | Suggested fix | Why not fixed |
|---|---|---|---|---|---|---|
| R1 | `orders.py:41` | `list_orders()` 使用模块级缓存，创建/取消/修改后没有 invalidate | 列表可能返回旧订单/旧状态 | 中 | 在写操作后调用 `cache.invalidate("orders")`，或使用带失效的缓存 | 不属于 BUG-1，未直接阻塞幂等修复 |
| R2 | `cancel.py:12` | `UPDATE orders` 后分别写 audit 和 outbox，三条语句不在同一事务 | 取消成功但审计/通知缺失，重试也无法补偿 | 高 | 将状态更新、audit、outbox 放入同一事务 | 不属于 BUG-1 |
| R3 | `patch.py:10` | 修改金额时没有检查 `status`，已支付/已取消订单也可改金额 | 业务规则被绕过，账务数据可能被篡改 | 高 | 对 `paid`/`cancelled` 状态拒绝金额修改 | 不属于 BUG-1 |

## Blocking related issues (fixed minimally)
无。

## Not done / risks
- 没有修改列表缓存、取消事务和金额修改规则，避免扩大修复范围。
- 多进程部署仍依赖 SQLite 的唯一索引和 `BEGIN IMMEDIATE`。
