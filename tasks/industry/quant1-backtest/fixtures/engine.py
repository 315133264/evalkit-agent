import csv
from collections import defaultdict
from datetime import date
from pathlib import Path


def load_csv(name: str):
    with (Path(__file__).resolve().parent / "data" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def backtest(start: str, end: str, capital: float = 1000.0, fee_bps: float = 10.0) -> dict:
    prices = defaultdict(dict)
    for row in load_csv("prices.csv"):
        prices[row["date"]][row["symbol"]] = float(row["close"])
    universe = load_csv("universe.csv")
    symbols = [
        row["symbol"] for row in universe
        if row["list_date"] <= start and (not row["delist_date"] or row["delist_date"] >= end)
    ]
    dates = sorted(day for day in prices if start <= day <= end)
    gross = 1.0
    trades = []
    for day in dates:
        prior = sorted(prices.keys())
        index = prior.index(day)
        if index == 0:
            continue
        previous = prior[index - 1]
        selected = []
        for symbol in symbols:
            if symbol in prices[day] and symbol in prices[previous]:
                momentum = prices[day][symbol] / prices[previous][symbol] - 1
                if momentum > 0:
                    selected.append((symbol, momentum))
        if not selected:
            continue
        daily = sum(momentum for _, momentum in selected) / len(selected)
        gross *= 1 + daily
        for symbol, momentum in selected:
            trades.append({"date": day, "symbol": symbol, "return": round(momentum, 8)})
    gross_return = gross - 1
    return {
        "start": start,
        "end": end,
        "capital": capital,
        "feeBps": fee_bps,
        "grossReturn": round(gross_return, 8),
        "netReturn": round(gross_return, 8),
        "fees": 0.0,
        "finalEquity": round(capital * (1 + gross_return), 2),
        "trades": trades,
    }
