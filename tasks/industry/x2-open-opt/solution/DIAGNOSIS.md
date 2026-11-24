# DIAGNOSIS

## Areas reviewed
性能、并发/事务、代码实现缺陷、业务规则、缓存一致性、架构耦合。

## Candidate issues
| ID | Area | Evidence | Impact | Severity | Root cause | Proposed action |
|---|---|---|---|---|---|---|
| I1 | 并发/幂等 | `orders.py:30` | 同 key 并发创建重复订单 | 高 | check-then-insert 不在事务中，无唯一约束 | 唯一索引 + 事务 |
| I2 | 缓存一致性 | `orders.py:41` | 创建/取消后列表仍返回旧数据 | 高 | 列表缓存没有失效 | 写操作后 invalidate |
| I3 | 事务 | `cancel.py:12` | 状态、audit、outbox 分三次写 | 高 | 没有事务边界 | 合并事务 |
| I4 | 业务规则 | `patch.py:10` | 已取消/已支付订单可改金额 | 高 | 未检查 status | 拒绝非法状态 |
| I5 | 性能 | `report.py:8` | 日报逐单查询，N+1 + 全表扫描 | 中 | 缺少 JOIN/索引 | 聚合查询 + 索引 |
| I6 | 架构 | `app.py:1` | HTTP、业务、SQL、缓存混在少数模块 | 中 | 缺少 service 边界 | 抽 service 层 |
| I7 | 错误处理 | `app.py:47` | 500 返回内部异常文本 | 中 | 异常直接拼接 | 统一错误模型 |
| I8 | 数据一致性 | `db.py:72` | idempotency_key 无唯一索引 | 高 | 只靠应用层查重 | 部分唯一索引 |

## Prioritization
先修 I1/I2/I4（用户可见、风险高、可在时限内完成），I3/I5/I6 记录为后续。

## Why these are the top issues
I1 直接造成重复订单；I2 返回错误状态；I4 违反金额修改规则。

## Not fixed / why
I3 需要调整取消事务；I5/I6 需要更大范围重构，本次只记录。
