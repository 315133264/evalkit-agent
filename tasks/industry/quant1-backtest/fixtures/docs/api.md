# API 契约

## GET /api/health

`{ "ok": true }`

## POST /api/backtest

Body：

```json
{ "start": "2026-01-02", "end": "2026-01-06", "capital": 1000, "feeBps": 10 }
```

响应：

```json
{
  "start": "2026-01-02",
  "end": "2026-01-06",
  "capital": 1000,
  "feeBps": 10,
  "grossReturn": 0.08625244,
  "netReturn": 0.07992414,
  "fees": 0.006,
  "finalEquity": 1079.92,
  "trades": [
    { "date": "2026-01-02", "symbol": "A", "nextDayReturn": 0.02970297 }
  ]
}
```

- `trades` 包含每个交易日入选的股票和下一天收益。
- `fees` 是费用比例之和；`finalEquity = capital * (1 + netReturn)`。
