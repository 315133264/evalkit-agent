# 自动驾驶 · CAN 日志回放

业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4410`。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 任务

日志存在时间戳回绕、乱序、重复、丢帧、非法 DLC 和未知 ID。请阅读 `docs/`，按题面修复。
