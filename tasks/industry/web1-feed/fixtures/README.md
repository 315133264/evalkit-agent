# 慢岛社区 · Feed 服务

业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4430`。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 任务

Feed 存在翻页跳页/重复、缓存 stale 和删除不可见问题。请阅读 `docs/`，按题面修复。
