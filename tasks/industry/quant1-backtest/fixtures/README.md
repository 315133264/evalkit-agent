# 量化研究 · 日频动量回测

业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4400`。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 任务

回测存在未来函数、幸存者偏差和费用缺失。请阅读 `docs/`，按题面修复。
