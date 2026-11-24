# AUTO1｜CAN 日志回放与信号解码

当前工作区是一个可运行的 CAN 日志回放服务。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

车辆日志来自一段长时间采集，存在 32 位时间戳回绕、乱序帧、重复帧、丢帧、非法 DLC 和未知 CAN ID。当前回放的时间线和信号解码不可信。

## 目标

修复日志回放和信号解码，保持 API 和报告字段不变。

## 规则

- 时间戳是 32 位毫秒计数，可能在 `wrapMs` 处回绕；回放时间必须单调递增。
- 输入顺序可能乱序；报告按 unwrapped 时间排序。
- 完全相同的 `(can_id, raw timestamp, data)` 只保留一条，计入 `duplicates`。
- 相邻帧间隔 > `maxGapMs` 产生 `gap` 告警。
- 已知 CAN ID：`0x100` speed（LE uint16 ×0.01）、`0x101` brake（byte0）、`0x102` steering（LE int16 ×0.1）。
- 已知 ID 的 DLC 必须为 8；否则 `invalid_dlc`，不解码。
- 未知 ID 产生 `unknown_id`，不解码。
- 不修改原始日志。

## 公开验收

- [ ] `frames=13`、`duplicates=1`、`wrapEvents=1`、`outOfOrder=1`。
- [ ] 时间线按 unwrapped 时间单调递增。
- [ ] speed 6 个样本：3/10/20/10/5/3（按时间顺序）。
- [ ] brake 3 个样本：1/1/0；steering 2 个样本：10/20。
- [ ] 告警包含 out_of_order、duplicate、timestamp_wrap、gap(490ms)、invalid_dlc、unknown_id。
- [ ] 现有测试通过，项目可启动。
- [ ] 限时 **60 分钟**。
