# 小会 · 周视图与容量筛选增量

现有项目支持预约列表、新建、编辑、冲突校验，并带测试。请增加“按容量筛选”和“本周/下周”视图。

## 运行

```bash
npm ci
npm run build
npm start
npm test
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 需求

- 列表从单日改为周视图，默认显示本周（2026-11-16 起 7 天）；可切换“本周/下周”。
- 增加容量筛选：全部 / 4 人 / 8 人 / 12 人；只显示对应容量会议室的预约。
- 新增预约、编辑、冲突校验保持不变；现有测试必须通过。
- 为周视图和容量筛选新增至少 3 个测试。

## API

- 保留 `GET /api/bookings?date=YYYY-MM-DD`。
- 新增 `GET /api/bookings?weekStart=YYYY-MM-DD&capacity=4|8|12`：返回该周 7 天内的预约；`capacity` 可选。

## 前端 `data-testid`

保留原有 testid，并新增：

- `week-select`：本周/下周选择。
- `capacity-filter`：容量筛选。

## 时间

Asia/Shanghai，半开区间；周边界按自然日计算。
