import csv
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH", "data/recon.db"))


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "data"))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ledger (
                txn_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                type TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS gateway (
                gateway_id TEXT PRIMARY KEY,
                txn_id TEXT NOT NULL,
                type TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                settled_at TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                idempotency_key TEXT,
                date TEXT NOT NULL,
                report_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_idempotency "
            "ON runs(idempotency_key) WHERE idempotency_key IS NOT NULL"
        )
        count = conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]
        if count == 0:
            for filename, table in (("ledger.csv", "ledger"), ("gateway.csv", "gateway")):
                path = data_dir() / filename
                if not path.is_file():
                    continue
                with path.open(encoding="utf-8", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                if table == "ledger":
                    conn.executemany(
                        "INSERT OR IGNORE INTO ledger VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [(r["txn_id"], r["order_id"], r["type"], int(r["amount"]), r["currency"], r["occurred_at"], r["status"]) for r in rows],
                    )
                else:
                    conn.executemany(
                        "INSERT OR IGNORE INTO gateway VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [(r["gateway_id"], r["txn_id"], r["type"], int(r["amount"]), r["currency"], r["settled_at"], r["status"]) for r in rows],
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
            return cursor.lastrowid or 0
    finally:
        conn.close()
