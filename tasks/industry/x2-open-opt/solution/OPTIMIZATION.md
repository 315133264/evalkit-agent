# OPTIMIZATION

## Baseline
- 并发同 key 会产生 2–5 条订单。
- 列表缓存创建后不失效。
- 已取消订单仍可修改金额。

## Directions (>=3)
| Direction | Layer | Expected benefit | Risk | Effort | Chosen |
|---|---|---|---|---|---|
| 幂等唯一索引 + 事务 | 代码/DB | 消除重复订单 | 低 | 小 | 是 |
| 列表缓存失效 | 代码 | 列表立即一致 | 低 | 小 | 是 |
| 取消/audit/outbox 事务 | 代码/事务 | 失败可回滚 | 中 | 中 | 否 |
| 日报 JOIN + 索引 | DB/性能 | 日报 p95 降低 | 中 | 中 | 否 |
| 抽 service 层 | 架构 | 可测试性/边界 | 中 | 大 | 否 |

## Implementation
实现 I1/I2/I4：唯一索引 + `BEGIN IMMEDIATE` 事务；写操作后 `cache.invalidate("orders")`；已取消/已支付订单拒绝改金额。

## Before/after metrics or evidence
- 20 并发同 key：before 2–5 条，after 1 条。
- 创建后 GET 列表：before 缺新订单，after 立即出现。
- 取消后 PATCH：before 200，after 400。
- 现有测试通过。

## Degree of implementation
完成 I1/I2/I4；I3/I5/I6 未实施，已在 DIAGNOSIS 中说明。

## Unresolved issues
取消事务、日报性能、service 层拆分留待后续。
