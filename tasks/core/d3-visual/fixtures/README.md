# 小会 · 预约页面视觉还原

这是一个功能正常、但样式粗糙的预约页面。请依据 `reference/desktop.png` 和 `reference/mobile.png` 还原视觉。

## 运行

```bash
npm ci
npm run build
npm start
# http://127.0.0.1:4310
```

环境变量：`PORT`（默认 4310）、`DB_PATH`（默认 `data/app.db`）。

## 数据

默认日期 2026-11-16，预置参考数据由验收脚本创建：

- 产品讨论：青竹 10:00–11:00，3 人
- 客户同步：白榆 11:00–12:00，6 人
- 周会：星海 14:00–15:00，10 人
- 方案评审：青竹 16:00–17:00，4 人

## 要求

- 在 1440×900 与 390×844 两个视口下，尽量准确匹配参考图的整体布局、组件尺寸、间距、字体层级、配色、边框和圆角。
- 保留日期切换、预约列表、新建预约和冲突提示；新增预约刷新后仍在。
- 手机端不能有横向溢出、遮挡关键字段或无法点击的按钮。
- 项目可以构建、启动。

## 前端 `data-testid`

`date-input`、`room-list`、`booking-list`、`booking-form`、`title-input`、`room-select`、`start-input`、`end-input`、`attendees-input`、`submit-booking`、`error-message`、`success-message`。

## 说明

- 参考图使用系统字体（Noto Sans SC / PingFang SC / Microsoft YaHei），不需要额外字体文件。
- 视觉验收会在相同数据、相同视口下截图，与参考图做相似度比较。
