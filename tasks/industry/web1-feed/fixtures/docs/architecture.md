# 架构

- `app.py`：HTTP 路由。
- `feed.py`：Feed 查询、创建、删除、游标。
- `db.py`：SQLite、种子数据。
- `cache.py`：进程内缓存。

## 风险

- offset 分页在插入/删除后跳页/重复。
- 缓存未失效导致 stale。
- 软删除过滤。
- 游标编码/非法输入。
