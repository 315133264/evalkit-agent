# API 契约

- `GET /api/health`
- `POST /api/migrate` → `{schemaVersion, migrated, events, duplicatesRemoved, backfilled}`
- `POST /api/ingest` → `{imported, skipped}`
- `POST /api/backfill` → `{updated, schemaVersion}`
- `GET /api/report` → `{schemaVersion, events, totalAmount, status, duplicates}`

## 兼容性

不改变路径和字段名；可以增加字段，但不能删除/重命名现有字段。
