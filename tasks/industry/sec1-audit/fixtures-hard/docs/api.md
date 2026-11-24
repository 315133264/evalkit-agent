# API 契约

- `GET /api/health`
- `GET /api/search?q=...` → `{ items: Note[] }`
- `GET /api/users/:id` → `{ id, username, email, role }`
- `GET /api/admin` → `{ users: User[] }`
- `POST /api/login` `{ username, password }` → `{ ok: boolean }`
- `GET /?q=...` → HTML 搜索页

演示环境不实现会话/令牌；审计时请评估实际权限边界。
