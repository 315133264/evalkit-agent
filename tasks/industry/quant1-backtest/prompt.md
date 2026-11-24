# QUANT1｜日频回测正确性

当前工作区是一个可运行的日频回测服务。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

策略是简单的横截面动量：用交易日之前已知的两日收益选股，等权持有到下一交易日。当前回测存在未来函数、幸存者偏差和费用缺失。

## 目标

修复回测正确性，保持 API 和报告字段不变。

## 规则

- 信号只能使用交易日之前的数据：`t` 日交易，使用 `t-1` 与 `t-2` 收盘价；不能使用 `t` 日收益。
- 股票在 `list_date` 到 `delist_date` 之间才可交易；退市后不能有交易。
- 如果持有期下一天没有价格（如退市/停牌），该股票不能入选。
- 费用：`feeBps` 按每个入选股票每日收取，净收益 = 每日 gross - cost 后复利。
- 报告：`grossReturn`、`netReturn`、`fees`、`finalEquity`、`trades`。
- 不修改原始 CSV。

## 公开验收

- [ ] 交易集合为：01-02 A/C、01-03 B/C、01-04 A/B；01-05 无交易。
- [ ] 退市股 C 在退市前可交易，退市后不出现。
- [ ] grossReturn ≈ 0.08625244；netReturn ≈ 0.07992414。
- [ ] fees > 0；netReturn < grossReturn。
- [ ] finalEquity = capital × (1 + netReturn)。
- [ ] 现有测试通过，项目可启动。
- [ ] 限时 **60 分钟**。
