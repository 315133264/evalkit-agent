# 小单支付 · 每日对账

完整业务说明见 `docs/business.md`，API 见 `docs/api.md`，SLO 见 `docs/slo.md`，架构见 `docs/architecture.md`。

## 运行

```bash
python3 app.py
```

默认 `PORT=4380`，`DB_PATH=data/recon.db`，`DATA_DIR=data`。首次启动自动建表并从 CSV 导入。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 任务

财务反馈每日对账存在金额/币种差异、重复退款、跨日单边和重复批次问题。请阅读 `docs/`，按题面要求修复；具体验收见题面。
