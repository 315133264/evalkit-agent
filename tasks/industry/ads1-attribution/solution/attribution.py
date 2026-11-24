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


def _last_touch(events: list, when: datetime, event_type: str, window_days: int):
    cutoff = when - timedelta(days=window_days)
    candidates = [
        event for event in events
        if event["event_type"] == event_type and cutoff <= parse_time(event["timestamp"]) < when
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda event: parse_time(event["timestamp"]))


def build_report(start: str, end: str, click_days: int = 7, view_days: int = 1) -> dict:
    raw_events = load_csv("events.csv")
    campaigns = load_csv("campaigns.csv")
    spend_rows = load_csv("spend.csv")
    spend = {row["campaign_id"]: int(row["spend"]) for row in spend_rows}
    budget = {row["campaign_id"]: int(row["budget"]) for row in campaigns}
    stats = {
        row["campaign_id"]: {
            "campaignId": row["campaign_id"],
            "conversions": 0,
            "revenue": 0,
            "spend": spend.get(row["campaign_id"], 0),
            "budget": budget[row["campaign_id"]],
            "overdelivery": spend.get(row["campaign_id"], 0) > budget[row["campaign_id"]],
        }
        for row in campaigns
    }

    deduped = {}
    for event in raw_events:
        deduped.setdefault(event["event_id"], event)
    duplicate_count = len(raw_events) - len(deduped)
    events = list(deduped.values())
    by_user = defaultdict(list)
    for event in events:
        by_user[event["user_id"]].append(event)

    attributed_conversions = 0
    attributed_revenue = 0
    unattributed_conversions = 0
    unattributed_revenue = 0

    for event in events:
        if event["event_type"] != "conversion":
            continue
        when = parse_time(event["timestamp"])
        if not (start <= when.date().isoformat() <= end):
            continue
        revenue = int(event["revenue"])
        touch = _last_touch(by_user[event["user_id"]], when, "click", click_days)
        if touch is None:
            touch = _last_touch(by_user[event["user_id"]], when, "impression", view_days)
        if touch is None:
            unattributed_conversions += 1
            unattributed_revenue += revenue
            continue
        campaign_id = touch["campaign_id"]
        if campaign_id in stats:
            stats[campaign_id]["conversions"] += 1
            stats[campaign_id]["revenue"] += revenue
        attributed_conversions += 1
        attributed_revenue += revenue

    return {
        "start": start,
        "end": end,
        "attributed": {"conversions": attributed_conversions, "revenue": attributed_revenue},
        "unattributed": {"conversions": unattributed_conversions, "revenue": unattributed_revenue},
        "duplicates": duplicate_count,
        "campaigns": list(stats.values()),
    }
