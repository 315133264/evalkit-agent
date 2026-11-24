# API 契约

## GET /api/feed?limit=3&cursor=...

响应：

```json
{ "items": [{"id": 10, "author": "user1", "body": "post 10", "createdAt": "..."}], "nextCursor": "..." }
```

- `limit` 1–20，默认 3。
- `nextCursor` 为 null 表示没有更多。
- 非法 cursor 返回 400。

## POST /api/posts

Body：`{ "author": "user", "body": "hello" }` → `201` 帖子对象。

## DELETE /api/posts/:id

`200 { "ok": true }`；不存在 `404`。

## 兼容性

不改变路径、请求字段和响应字段。
