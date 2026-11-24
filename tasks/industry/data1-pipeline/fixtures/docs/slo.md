# SLO

- migrate 后 schemaVersion=2，唯一事件 6 条。
- 重复 migrate 不重复删除/回填。
- ingest 两次 imported=0、skipped=7。
- backfill 两次 updated=0。
- report：events=6、totalAmount=1300、status normal4/zero1/high1、duplicates=0。
- 原始 CSV 不变。
