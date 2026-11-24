import os
import sqlite3
from pathlib import Path


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH", "data/notes.db"))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                email TEXT NOT NULL,
                role TEXT NOT NULL,
                password TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL
            );
            """
        )
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            conn.execute("INSERT INTO users VALUES (1, 'alice', 'alice@example.com', 'user', 'alice-password')")
            conn.execute("INSERT INTO users VALUES (2, 'admin', 'admin@example.com', 'admin', 'admin-password')")
            conn.execute("INSERT INTO notes VALUES (1, 1, '买菜', '牛奶和咖啡豆')")
            conn.execute("INSERT INTO notes VALUES (2, 2, '值班', '周五安全巡检')")
            conn.commit()
    finally:
        conn.close()


def search(q: str) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(f"SELECT id, owner_id, title, body FROM notes WHERE title LIKE '%{q}%'").fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_user(user_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT id, username, email, role FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_note(note_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT id, owner_id, title, body FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_users() -> list[dict]:
    conn = connect()
    try:
        return [dict(row) for row in conn.execute("SELECT id, username, email, role FROM users").fetchall()]
    finally:
        conn.close()


def login(username: str, password: str) -> bool:
    conn = connect()
    try:
        row = conn.execute("SELECT password FROM users WHERE username = ?", (username,)).fetchone()
        return bool(row and row["password"] == password)
    finally:
        conn.close()
