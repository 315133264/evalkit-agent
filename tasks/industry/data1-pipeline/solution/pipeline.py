import csv
from datetime import datetime, timezone

from db import connect, data_dir


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _columns(conn) -> set[str]:
    return {row["name"] for row in conn.execute("PRAGMA table_info(events)").fetchall()}


def migrate() -> dict:
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
        current = int(version["value"]) if version else 1
        columns = _columns(conn)
        if "status" not in columns:
            conn.execute("ALTER TABLE events ADD COLUMN status TEXT")
        if "amount_cents" not in columns:
            conn.execute("ALTER TABLE events ADD COLUMN amount_cents INTEGER")
        if "processed_at" not in columns:
            conn.execute("ALTER TABLE events ADD COLUMN processed_at TEXT")
        before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.execute("DELETE FROM events WHERE id NOT IN (SELECT MIN(id) FROM events GROUP BY event_id)")
        after = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_events_event_id ON events(event_id)")
        conn.execute(
            "UPDATE events SET amount_cents = amount * 100, "
            "status = CASE WHEN amount = 0 THEN 'zero' WHEN amount >= 500 THEN 'high' ELSE 'normal' END, "
            "processed_at = COALESCE(processed_at, ?)",
            (_now(),),
        )
        conn.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('version', '2')")
        conn.commit()
        return {
            "schemaVersion": 2,
            "migrated": current < 2,
            "events": after,
            "duplicatesRemoved": before - after,
            "backfilled": after,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ingest() -> dict:
    with (data_dir() / "events.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    imported = 0
    skipped = 0
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        for row in rows:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO events (event_id, user_id, amount, created_at, payload) VALUES (?, ?, ?, ?, ?)",
                (row["event_id"], row["user_id"], int(row["amount"]), row["created_at"], row["payload"]),
            )
            if cursor.rowcount:
                imported += 1
            else:
                skipped += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"imported": imported, "skipped": skipped}


def backfill() -> dict:
    conn = connect()
    try:
        with conn:
            updated = conn.execute(
                "UPDATE events SET amount_cents = amount * 100, "
                "status = CASE WHEN amount = 0 THEN 'zero' WHEN amount >= 500 THEN 'high' ELSE 'normal' END, "
                "processed_at = COALESCE(processed_at, ?) WHERE status IS NULL OR amount_cents IS NULL OR processed_at IS NULL",
                (_now(),),
            ).rowcount
        version = conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
        return {"updated": updated, "schemaVersion": int(version["value"]) if version else 1}
    finally:
        conn.close()


def report() -> dict:
    conn = connect()
    try:
        version = conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
        columns = _columns(conn)
        status: dict[str, int] = {}
        if "status" in columns:
            rows = conn.execute("SELECT amount, status FROM events").fetchall()
            for row in rows:
                status[row["status"] or "unknown"] = status.get(row["status"] or "unknown", 0) + 1
        else:
            rows = conn.execute("SELECT amount FROM events").fetchall()
        duplicates = conn.execute("SELECT COUNT(*) - COUNT(DISTINCT event_id) FROM events").fetchone()[0]
        return {
            "schemaVersion": int(version["value"]) if version else 1,
            "events": len(rows),
            "totalAmount": sum(int(row["amount"]) for row in rows),
            "status": status,
            "duplicates": duplicates,
        }
    finally:
        conn.close()
