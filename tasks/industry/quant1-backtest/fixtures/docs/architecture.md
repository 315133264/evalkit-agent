# 架构

- `app.py`：HTTP/JSON。
- `engine.py`：价格/universe 加载、信号、组合、费用、指标。
- `data/prices.csv`、`data/universe.csv`：输入。

## 数据流

CSV → engine → 交易/收益 → API。

## 风险

- 信号时点/未来函数。
- 退市/停牌边界。
- 费用和复利口径。
- 浮点精度/指标一致性。
