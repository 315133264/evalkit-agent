import csv
from collections import defaultdict
from pathlib import Path


def load_csv(name: str):
    with (Path(__file__).resolve().parent / "data" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def backtest(start: str, end: str, capital: float = 1000.0, fee_bps: float = 10.0) -> dict:
    prices = defaultdict(dict)
    for row in load_csv("prices.csv"):
        prices[row["date"]][row["symbol"]] = float(row["close"])
    universe = {row["symbol"]: row for row in load_csv("universe.csv")}
    dates = sorted(prices)
    trade_dates = [day for day in dates if start <= day < end]
    gross_nav = 1.0
    net_nav = 1.0
    fees_total = 0.0
    trades = []
    for day in trade_dates:
        index = dates.index(day)
        if index < 2 or index + 1 >= len(dates):
            continue
        next_day = dates[index + 1]
        previous_day = dates[index - 1]
        two_back = dates[index - 2]
        selected = []
        for symbol, row in universe.items():
            if row["list_date"] > day:
                continue
            if row["delist_date"] and day >= row["delist_date"]:
                continue
            if symbol not in prices[two_back] or symbol not in prices[previous_day] or symbol not in prices[day] or symbol not in prices[next_day]:
                continue
            momentum = prices[previous_day][symbol] / prices[two_back][symbol] - 1
            if momentum > 0:
                next_return = prices[next_day][symbol] / prices[day][symbol] - 1
                selected.append((symbol, next_return))
        if not selected:
            continue
        daily_gross = sum(value for _, value in selected) / len(selected)
        cost = fee_bps / 10000 * len(selected)
        gross_nav *= 1 + daily_gross
        net_nav *= 1 + daily_gross - cost
        fees_total += cost
        for symbol, next_return in selected:
            trades.append({"date": day, "symbol": symbol, "nextDayReturn": round(next_return, 8)})
    gross_return = gross_nav - 1
    net_return = net_nav - 1
    return {
        "start": start,
        "end": end,
        "capital": capital,
        "feeBps": fee_bps,
        "grossReturn": round(gross_return, 8),
        "netReturn": round(net_return, 8),
        "fees": round(fees_total, 8),
        "finalEquity": round(capital * (1 + net_return), 2),
        "trades": trades,
    }
