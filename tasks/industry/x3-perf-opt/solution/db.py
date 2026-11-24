import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

METRICS = {"requests": 0, "db_queries": 0, "cache_hits": 0, "cache_misses": 0}
_METRICS_LOCK = threading.Lock()


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH", "data/orders.db"))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def incr(name: str, value: int = 1) -> None:
    with _METRICS_LOCK:
        METRICS[name] = METRICS.get(name, 0) + value


def metrics() -> dict:
    with _METRICS_LOCK:
        return dict(METRICS)


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    incr("db_queries")
    conn = connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    incr("db_queries")
    conn = connect()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def execute(sql: str, params: tuple = ()) -> int:
    incr("db_queries")
    conn = connect()
    try:
        with conn:
            cursor = conn.execute(sql, params)
            return cursor.lastrowid or 0
    finally:
        conn.close()


def init_db() -> None:
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                customer TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL,
                idempotency_key TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                action TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                event TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                sku TEXT NOT NULL,
                qty INTEGER NOT NULL,
                unit_price INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_orders_created_at ON orders(created_at);
            CREATE INDEX IF NOT EXISTS idx_order_items_order_id ON order_items(order_id);
            """
        )
    finally:
        conn.close()


def seed_large() -> None:
    if os.environ.get("SEED_LARGE", "0") != "1":
        return
    conn = connect()
    try:
        count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        if count:
            return
        rows = int(os.environ.get("SEED_ROWS", "20000"))
        created = now()
        day = today()
        with conn:
            for index in range(rows):
                order_id = f"seed-{index:06d}"
                conn.execute(
                    "INSERT INTO orders (id, customer, amount, status, idempotency_key, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (order_id, f"customer-{index % 100}", 100 + index % 900, "created", None, f"{day}T00:00:00+00:00", created),
                )
                for item in range(3):
                    conn.execute(
                        "INSERT INTO order_items (order_id, sku, qty, unit_price) VALUES (?, ?, ?, ?)",
                        (order_id, f"SKU-{index % 50}-{item}", 1, 10 + item),
                    )
    finally:
        conn.close()
