import base64
import binascii
import json

from db import execute, now, query, query_one


def serialize(row) -> dict:
    return {
        "id": row["id"],
        "author": row["author"],
        "body": row["body"],
        "createdAt": row["created_at"],
    }


def _encode_cursor(created_at: str, post_id: int) -> str:
    raw = json.dumps([created_at, post_id], ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[str, int]:
    try:
        raw = base64.b64decode(cursor.encode("ascii"), altchars=b"-_", validate=True)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, list) or len(data) != 2:
            raise ValueError("cursor payload must be [created_at, id]")
        created_at, post_id = data
        if not isinstance(created_at, str) or not isinstance(post_id, int) or isinstance(post_id, bool):
            raise ValueError("cursor types are invalid")
        if post_id < 0:
            raise ValueError("cursor id must be non-negative")
    except (ValueError, TypeError, json.JSONDecodeError, binascii.Error, UnicodeDecodeError) as exc:
        raise ValueError("非法 cursor") from exc
    return created_at, post_id


def list_feed(limit: int, cursor: str | None) -> dict:
    if cursor:
        created_at, post_id = _decode_cursor(cursor)
        rows = query(
            "SELECT * FROM posts WHERE deleted = 0 AND (created_at < ? OR (created_at = ? AND id < ?)) "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (created_at, created_at, post_id, limit + 1),
        )
    else:
        rows = query(
            "SELECT * FROM posts WHERE deleted = 0 ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit + 1,),
        )
    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = _encode_cursor(page[-1]["created_at"], page[-1]["id"]) if has_more and page else None
    return {"items": [serialize(row) for row in page], "nextCursor": next_cursor}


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
