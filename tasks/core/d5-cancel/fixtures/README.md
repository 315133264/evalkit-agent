# 小会 · 会议室预约（取消预约增量）

现有项目支持预约列表、新建、编辑、冲突校验，并有测试。当前需要增加“取消预约”。

## 运行

```bash
npm ci
npm run build
npm start
npm test
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 现有功能

- `GET /api/rooms`
- `GET /api/bookings?date=YYYY-MM-DD`
- `POST /api/bookings`
- `PUT /api/bookings/:id`
- 前端：日期切换、预约列表、新建/编辑、冲突提示。

## 需要增加

- `DELETE /api/bookings/:id`：取消未来预约。
- 只能取消开始时间晚于当前时间的预约；已开始/已结束/已取消的预约不能取消。
- 取消前二次确认；取消后默认列表不显示，时段释放，可重新预约。
- `GET /api/bookings?date=YYYY-MM-DD&includeCancelled=1`：包含已取消记录。
- 前端增加“显示已取消”开关，显示取消时间。
- 服务端校验；绕过前端直接调用接口同样生效。
- 现有测试必须通过；为取消规则新增至少 3 个测试。

## 前端 `data-testid`

`date-input`、`room-list`、`booking-list`、`booking-form`、`title-input`、`room-select`、`start-input`、`end-input`、`attendees-input`、`submit-booking`、`edit-booking`、`cancel-edit`、`cancel-booking`、`show-cancelled`、`error-message`、`success-message`。

## 时间

Asia/Shanghai，半开区间，相邻预约允许。建议用未来日期（如 2030-01-01）测试取消。
