# 架构说明

## 模块

- `app.py`：HTTP 路由/JSON。
- `recon.py`：匹配、分类、报告、批次持久化。
- `db.py`：SQLite 连接、建表、CSV 导入。
- `data/ledger.csv`、`data/gateway.csv`：对账输入。

## 数据流

CSV → SQLite（ledger/gateway）→ recon 匹配 → runs/report/audit → API。

## 存储

- SQLite，WAL。
- runs 保存报告 JSON；audit 保存审计。

## 部署

- 单进程 Python HTTP 服务。
- `PORT`、`DB_PATH`、`DATA_DIR` 环境变量。

## 已知风险

- 日期/时区转换。
- 重复结算/重复退款。
- 金额/币种/状态不一致。
- 幂等键并发。
- 单边缺失和 totals 口径。
