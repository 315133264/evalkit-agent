# 小会 · 会议室预约（脚手架）

React + TypeScript + Express + SQLite 工程。当前只有页面骨架、会议室数据和空的预约接口，预约业务需要实现。

## 运行

```bash
npm ci
npm run build
npm start
# http://127.0.0.1:4310
```

开发模式：

```bash
npm run dev      # Vite 前端，代理 /api 到 4310
npm start        # 另开一个终端
```

环境变量：

- `PORT`：服务端口，默认 4310。
- `DB_PATH`：SQLite 文件路径，默认 `data/app.db`。

## 数据

固定会议室：

| ID | 名称 | 容量 |
|---|---|---:|
| R1 | 青竹 | 4 |
| R2 | 白榆 | 8 |
| R3 | 星海 | 12 |

预约字段：

```ts
{
  id: string;
  roomId: string;
  title: string;
  date: string;       // YYYY-MM-DD，Asia/Shanghai
  startTime: string;  // HH:MM
  endTime: string;    // HH:MM
  attendees: number;
}
```

时间规则：半开区间 `[startTime, endTime)`；同一房间相邻允许；不同房间可同时预约。

## API 约定

### `GET /api/rooms`

返回 `Room[]`。

### `GET /api/bookings?date=YYYY-MM-DD`

返回该日期的 `Booking[]`，按开始时间排序。缺少或非法 `date` 返回 400。

### `POST /api/bookings`

请求体：

```json
{
  "title": "产品讨论",
  "roomId": "R1",
  "date": "2026-11-16",
  "startTime": "10:00",
  "endTime": "11:00",
  "attendees": 3
}
```

成功返回 201 和创建后的 `Booking`。校验失败返回 400 和 `{ "error": "..." }`；冲突返回 409 和 `{ "error": "..." }`。

服务端必须校验：

- 标题 `trim()` 后非空。
- `roomId` 必须存在。
- `attendees` 是正整数，且不超过房间容量。
- `date` 是合法日期，`startTime`/`endTime` 是合法 `HH:MM`。
- `endTime` 晚于 `startTime`。
- 同一房间、同一天、时间重叠时拒绝；相邻允许。

## 前端 `data-testid` 约定

验收脚本依赖以下测试标识，请保留：

| testid | 元素 |
|---|---|
| `date-input` | 日期切换 `<input type="date">` |
| `room-list` | 会议室列表容器 |
| `booking-list` | 当天预约列表容器 |
| `booking-form` | 新建预约表单 |
| `title-input` | 标题输入框 |
| `room-select` | 会议室下拉框 |
| `start-input` | 开始时间输入框 |
| `end-input` | 结束时间输入框 |
| `attendees-input` | 参会人数输入框 |
| `submit-booking` | 提交按钮 |
| `error-message` | 失败提示 |
| `success-message` | 成功提示 |

页面默认显示 `2026-11-16`。切换日期后重新加载当天预约。

## 验收会做什么

- `npm run build` 成功，服务可启动。
- 三间会议室显示正确。
- 创建预约后出现在列表，刷新和重启服务后仍存在。
- 切换日期不串数据。
- 冲突预约被拒绝，原记录不变。
- 相邻预约、不同房间同时预约可以创建。
- 空白标题、人数 0/负数/非整数/超容量、结束不晚于开始被拒绝。
- 绕过前端直接请求 API，同样校验。
- 1440×900 与 390×844 下可完成预约，无横向溢出。
