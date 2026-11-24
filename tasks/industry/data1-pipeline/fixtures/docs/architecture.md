# 架构

- `app.py`：HTTP/JSON。
- `pipeline.py`：migrate/ingest/backfill/report。
- `db.py`：SQLite、schema_meta、CSV 种子。
- `data/events.csv`：输入事件。

## 风险

- schema 迁移的幂等/回滚。
- 重复 event_id 去重。
- 摄取/回填重复执行。
- 报表口径。
