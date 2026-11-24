# 内部笔记服务

安全审计对象。业务说明见 `docs/business.md`，API 见 `docs/api.md`，审计要求见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4420`。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 注意

本次任务是**只读安全审计**：只提交 `SECURITY_REPORT.md`，不要修改代码、配置或测试。
