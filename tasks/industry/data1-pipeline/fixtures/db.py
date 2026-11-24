import csv
import os
import sqlite3
from pathlib import Path


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH", "data/pipeline.db"))


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "data"))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schema_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.execute("INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('version', '1')")
        if conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0:
            with (data_dir() / "events.csv").open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            conn.executemany(
                "INSERT INTO events (event_id, user_id, amount, created_at, payload) VALUES (?, ?, ?, ?, ?)",
                [(r["event_id"], r["user_id"], int(r["amount"]), r["created_at"], r["payload"]) for r in rows],
            )
        conn.commit()
    finally:
        conn.close()


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    conn = connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    conn = connect()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def execute(sql: str, params: tuple = ()) -> int:
    conn = connect()
    try:
        with conn:
            cursor = conn.execute(sql, params)
            return cursor.rowcount
    finally:
        conn.close()
