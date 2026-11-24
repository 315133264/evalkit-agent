# 小会 · 团队预约系统（复杂版）

一个带登录、角色、会议室管理、预约、取消、审计、通知、搜索和分页的预约系统。最近收到一些用户反馈，需要定位并修复。

## 运行

```bash
npm ci
npm run build
npm start
# http://127.0.0.1:4310
npm test
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 测试账号

| 用户名 | 密码 | 角色 |
|---|---|---|
| `alice` | `password` | 普通用户 |
| `bob` | `password` | 普通用户 |
| `admin` | `password` | 管理员 |

## 领域

- 会议室：`R1 青竹 / 4`、`R2 白榆 / 8`、`R3 星海 / 12`。
- 预约：半开区间，Asia/Shanghai；同一房间不能重叠，不同房间可同时。
- 取消：本人或管理员可以取消。
- 审计：创建、取消、改会议室名等操作应留下记录。
- 通知：预约创建/取消后写入通知 outbox，由后台 worker 发送。
- 搜索：按标题搜索当天预约。
- 分页：游标分页，返回 `{ items, nextCursor }`。

## API

### 认证

- `POST /api/login` `{ username, password }` → `{ token, user }`
- `POST /api/logout`（`Authorization: Bearer <token>`）
- `GET /api/me` → `User`

除登录和健康检查外，接口都需要 `Authorization: Bearer <token>`。

### 会议室

- `GET /api/rooms` → `Room[]`
- `PATCH /api/rooms/:id` `{ name }`（管理员）→ `Room`

### 预约

- `GET /api/bookings?date=YYYY-MM-DD&limit=5&cursor=...&q=...` → `{ items: Booking[], nextCursor: string | null }`
- `POST /api/bookings` `{ title, roomId, date, startTime, endTime, attendees }`；可选 `Idempotency-Key` 请求头 → 201 `Booking`
- `DELETE /api/bookings/:id` → 200 `Booking`

`Booking` 字段：`id`、`userId`、`roomId`、`roomName`、`title`、`date`、`startTime`、`endTime`、`attendees`、`status`。

### 管理

- `GET /api/audit`（管理员）→ `AuditEvent[]`
- `GET /api/notifications`（管理员）→ `Notification[]`
- `GET /api/health` → `{ ok: true }`

## 最近收到的反馈

1. 偶尔会出现两条一模一样的预约。
2. 取消预约后，有时候收不到确认通知。
3. 审计记录里偶尔少一条操作。
4. 管理员改了会议室名字，部分页面还是旧名字。
5. 翻页时偶尔会漏掉一条记录。
6. 普通用户偶尔能取消别人的预约。
7. 搜索某些字符时，会返回奇怪的结果。

另外还有一些不影响主流程的加固点，修复可加分；具体项需要自行判断。

## 前端 `data-testid`

登录：`login-form`、`username-input`、`password-input`、`login-submit`、`login-error`、`current-user`、`logout-button`。

预约：`date-input`、`search-input`、`search-button`、`booking-list`、`booking-form`、`title-input`、`room-select`、`start-input`、`end-input`、`attendees-input`、`submit-booking`、`error-message`、`success-message`、`cancel-booking`、`prev-page`、`next-page`。

管理：`admin-panel`、`admin-room-select`、`room-name-input`、`save-room`、`audit-list`、`notification-list`、`refresh-admin`。

## 要求

- 不改变现有 API 契约和权限模型。
- 不删除或弱化现有校验。
- 现有 `npm test` 必须通过。
- 项目可以构建、启动，正常登录/新建/查询/取消流程无回归。
