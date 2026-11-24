# 小单 · 订单服务

完整业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4370`，`DB_PATH=data/orders.db`。首次启动自动建表。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 大数据集（日报/性能题）

```bash
SEED_LARGE=1 SEED_ROWS=20000 python3 app.py
```

## 任务

最近收到一些订单创建/取消/列表一致性相关的反馈。请阅读 `docs/`，按题面要求修复或诊断；具体验收见题面。
