from cache import get as cache_get
from cache import set as cache_set
from db import execute, now, query, query_one


def serialize(row) -> dict:
    return {
        "id": row["id"],
        "author": row["author"],
        "body": row["body"],
        "createdAt": row["created_at"],
    }


def list_feed(limit: int, cursor: str | None) -> dict:
    offset = int(cursor) if cursor else 0
    key = f"feed:{offset}:{limit}"
    cached = cache_get(key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    rows = query(
        "SELECT * FROM posts WHERE deleted = 0 ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    result = {
        "items": [serialize(row) for row in rows],
        "nextCursor": str(offset + limit) if len(rows) == limit else None,
    }
    cache_set(key, result)
    return result


def create_post(author: str, body: str) -> dict:
    if not author.strip() or not body.strip():
        raise ValueError("author/body 不能为空")
    post_id = execute("INSERT INTO posts (author, body, created_at, deleted) VALUES (?, ?, ?, 0)", (author.strip(), body.strip(), now()))
    return serialize(query_one("SELECT * FROM posts WHERE id = ?", (post_id,)))


def delete_post(post_id: int) -> bool:
    row = query_one("SELECT id FROM posts WHERE id = ? AND deleted = 0", (post_id,))
    if not row:
        return False
    execute("UPDATE posts SET deleted = 1 WHERE id = ?", (post_id,))
    return True
