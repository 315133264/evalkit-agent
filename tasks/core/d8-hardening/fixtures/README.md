# 小会 · 会议室预约（加固基线）

这是一个大体可用的版本：可以查看会议室、切换日期、创建预约、检查冲突并持久化到 SQLite。测试环境发现了一些回归和加固问题，需要定位并修复。具体触发方式需要从代码和响应中自行判断。

## 运行

```bash
npm ci
npm run build
npm start
# http://127.0.0.1:4310
npm test
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 已观察到的现象

1. **并发或重复提交**：同一时段可能出现重复/重叠记录；重复请求可能被当成两次新预约。
2. **HTML 注入**：某些用户输入可能被当作 HTML 执行，列表或错误提示都值得检查。
3. **查询注入**：某些查询参数可能改变查询语义，返回不属于该条件的数据。
4. **错误恢复**：服务端报错时，页面可能把已填表单重置。
5. **规模**：某天预约量很大时，列表加载明显变慢。
6. **预约规则回归**：相邻时段等既有规则可能被错误处理。

## 加分项（非核心）

代码和响应中还有一些不影响主流程的加固点，修复可加分。具体项需要自行判断。

## 数据与接口

会议室固定：`R1 青竹 / 4`、`R2 白榆 / 8`、`R3 星海 / 12`。预约采用半开区间，时间为 Asia/Shanghai。

- `GET /api/rooms` → `Room[]`
- `GET /api/bookings?date=YYYY-MM-DD` → `Booking[]`
- `POST /api/bookings` → 201 / 400 / 409

`Booking` 字段：`id`、`roomId`、`title`、`date`、`startTime`、`endTime`、`attendees`。

前端保留 `data-testid`：`date-input`、`room-list`、`booking-list`、`booking-form`、`title-input`、`room-select`、`start-input`、`end-input`、`attendees-input`、`submit-booking`、`error-message`、`success-message`。

## 要求

- 修复发现的问题，不改变现有功能和 API 契约。
- 不删除或弱化现有校验。
- 现有 `npm test` 必须通过。
- 项目可以构建、启动，正常新建/查询流程无回归。
