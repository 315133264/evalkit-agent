import csv
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

SHANGHAI = timezone(timedelta(hours=8))


def load_csv(name: str):
    path = Path(__file__).resolve().parent / "data" / name
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(SHANGHAI)


def build_report(start: str, end: str, click_days: int = 7, view_days: int = 1) -> dict:
    events = load_csv("events.csv")
    campaigns = load_csv("campaigns.csv")
    spend_rows = load_csv("spend.csv")
    spend = {row["campaign_id"]: int(row["spend"]) for row in spend_rows}
    budget = {row["campaign_id"]: int(row["budget"]) for row in campaigns}
    stats = {row["campaign_id"]: {"campaignId": row["campaign_id"], "conversions": 0, "revenue": 0, "spend": 0, "budget": budget[row["campaign_id"]], "overdelivery": False} for row in campaigns}
    attributed_conversions = 0
    attributed_revenue = 0
    unattributed_conversions = 0
    unattributed_revenue = 0
    duplicate_count = 0
    by_user = defaultdict(list)
    for event in events:
        by_user[event["user_id"]].append(event)
    for event in events:
        if event["event_type"] != "conversion":
            continue
        when = parse_time(event["timestamp"])
        if not (start <= when.date().isoformat() <= end):
            continue
        prior = [candidate for candidate in by_user[event["user_id"]] if parse_time(candidate["timestamp"]) < when and candidate["event_type"] != "conversion"]
        prior.sort(key=lambda item: parse_time(item["timestamp"]))
        revenue = int(event["revenue"])
        if prior:
            campaign_id = prior[-1]["campaign_id"]
            stats[campaign_id]["conversions"] += 1
            stats[campaign_id]["revenue"] += revenue
            attributed_conversions += 1
            attributed_revenue += revenue
        else:
            unattributed_conversions += 1
            unattributed_revenue += revenue
    for campaign_id, row in stats.items():
        row["spend"] = spend.get(campaign_id, 0)
        row["overdelivery"] = row["spend"] > row["budget"]
    return {
        "start": start,
        "end": end,
        "attributed": {"conversions": attributed_conversions, "revenue": attributed_revenue},
        "unattributed": {"conversions": unattributed_conversions, "revenue": unattributed_revenue},
        "duplicates": duplicate_count,
        "campaigns": list(stats.values()),
    }
