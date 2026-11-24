import csv
import json
from datetime import datetime, timezone

from db import data_dir, execute, query, query_one


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def migrate() -> dict:
    version = query_one("SELECT value FROM schema_meta WHERE key = 'version'")
    return {"schemaVersion": int(version["value"]) if version else 1, "migrated": False}


def ingest() -> dict:
    with (data_dir() / "events.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    imported = 0
    for row in rows:
        execute(
            "INSERT INTO events (event_id, user_id, amount, created_at, payload) VALUES (?, ?, ?, ?, ?)",
            (row["event_id"], row["user_id"], int(row["amount"]), row["created_at"], row["payload"]),
        )
        imported += 1
    return {"imported": imported, "skipped": 0}


def backfill() -> dict:
    return {"updated": 0, "schemaVersion": 1}


def report() -> dict:
    rows = query("SELECT amount FROM events")
    return {
        "schemaVersion": 1,
        "events": len(rows),
        "totalAmount": sum(int(row["amount"]) for row in rows),
        "status": {},
    }
