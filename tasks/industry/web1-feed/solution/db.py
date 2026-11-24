import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH", "data/feed.db"))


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
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                author TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        if conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 0:
            for index in range(1, 11):
                conn.execute(
                    "INSERT INTO posts (author, body, created_at, deleted) VALUES (?, ?, ?, 0)",
                    (f"user{index % 3}", f"post {index}", f"2026-11-16T00:00:{index:02d}+00:00"),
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


def now() -> str:
    return datetime.now(timezone.utc).isoformat()
