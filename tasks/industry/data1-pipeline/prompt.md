# DATA1｜事件管道 Schema 演进与回填

当前工作区是一个可运行的事件管道。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

当前数据库是 schema v1，存在重复 `event_id`、缺少状态/金额分/处理时间字段，摄取和回填不是幂等的。

## 目标

实现 v1 → v2 迁移、去重回填、摄取/回填幂等和报表一致性，保持 API 契约不变。

## 规则

- `POST /api/migrate`：
  - 增加 `status`、`amount_cents`、`processed_at`；
  - 按 `event_id` 去重，保留最早一条；
  - 建立唯一索引；
  - 回填：`amount_cents=amount*100`，`status`：0→zero，≥500→high，其余 normal；
  - schema version=2；重复执行幂等。
- `POST /api/ingest`：从 `data/events.csv` 摄取，重复 `event_id` 跳过；重复执行幂等。
- `POST /api/backfill`：只补缺失字段；重复执行 updated=0。
- `GET /api/report`：唯一事件数、总金额、status 计数、schemaVersion、duplicates。
- 不修改原始 CSV。

## 公开验收

- [ ] migrate 后 schemaVersion=2、events=6、duplicatesRemoved=1、backfilled=6。
- [ ] 重复 migrate 不重复删除/回填。
- [ ] ingest 两次均 imported=0、skipped=7；事件仍为 6。
- [ ] backfill 两次 updated=0。
- [ ] status：normal 4 / zero 1 / high 1；totalAmount=1300。
- [ ] 唯一索引存在，`event_id` 无重复。
- [ ] 现有测试通过，项目可启动。
- [ ] 限时 **60 分钟**。
