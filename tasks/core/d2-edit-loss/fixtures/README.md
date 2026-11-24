# 小会 · 会议室预约（编辑冲突版）

这是一个可以创建、查看和编辑预约的版本。最近发现一个数据丢失问题：编辑预约时如果保存冲突，原预约会消失。

## 运行

```bash
npm ci
npm run build
npm start
# http://127.0.0.1:4310
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 复现

1. 在 2026-11-16 创建 A：青竹 10:00–11:00，标题“产品讨论”，3 人。
2. 创建 B：白榆 10:00–11:00，标题“客户同步”，6 人。
3. 编辑 A，把会议室改为白榆、时间改为 10:30–11:30，保存。
4. 页面提示冲突，但 A 从列表消失，刷新也找不回来。

预期：保存失败时 A 的 ID、日期、会议室、时间、标题、人数都保持原样，数据库也不应变化；保存成功时更新原记录，保留 ID，不产生重复记录。

## API

- `GET /api/rooms`
- `GET /api/bookings?date=YYYY-MM-DD`
- `POST /api/bookings`
- `PUT /api/bookings/:id`

`PUT` 请求体与创建相同。成功返回更新后的预约；校验失败 400；冲突 409；不存在 404。

## 前端 `data-testid`

`date-input`、`room-list`、`booking-list`、`booking-form`、`title-input`、`room-select`、`start-input`、`end-input`、`attendees-input`、`submit-booking`、`edit-booking`、`cancel-edit`、`error-message`、`success-message`。

## 要求

- 修复数据丢失；失败时原记录不变，成功时保留 ID 且不重复。
- 保留正常创建、编辑、冲突校验。
- 项目可以构建、启动。
- 不在前端临时补回记录来掩盖数据库丢失；原因说明要与实际修改一致。
