# 数据平台 · 事件管道

业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4440`。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 任务

当前是 schema v1，存在重复 event_id 和非幂等摄取/回填。请阅读 `docs/`，按题面实现 v2 迁移和幂等。
