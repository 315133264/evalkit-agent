# 数据平台 · 事件管道

## 产品与目标

事件管道从 CSV 摄取用户事件，写入 SQLite。当前 schema v1 只有 event_id/user/amount/created_at/payload；需要迁移到 v2，增加状态、金额分、处理时间，并支持可重复的回填/摄取。

## 用户与角色

| 角色 | 权限 | 典型操作 |
|---|---|---|
| 数据工程师 | 迁移/摄取/回填 | 发布 schema、补数据 |
| 分析师 | 只读 | 查看报表 |

## 业务规则

- `event_id` 全局唯一；重复事件保留最早一条。
- `amount_cents = amount * 100`。
- `status`：amount=0 → zero；amount>=500 → high；否则 normal。
- migrate/ingest/backfill 都必须幂等。
- report 统计唯一事件、总金额、status 计数、duplicates 和 schemaVersion。
- 原始 CSV 不得修改。

## 数据模型

- events(id, event_id, user_id, amount, created_at, payload, **status**, **amount_cents**, **processed_at**)
- schema_meta(key, value)

## 非功能要求

- 迁移/摄取/回填 p95 ≤500ms（小数据）。
- 重复执行不产生重复数据/重复回填。
