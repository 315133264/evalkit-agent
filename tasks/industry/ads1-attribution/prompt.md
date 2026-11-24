# ADS1｜广告归因与预算

当前工作区是一个可运行的广告归因服务。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

广告运营反馈归因报表存在重复计数、窗口外转化被归因、点击/曝光优先级错误、预算超投未标记等问题。

## 目标

修复归因、去重和预算报表，保持 API 和报表字段不变。

## 规则

- 同一 `event_id` 只能计一次；重复事件计入 `duplicates`。
- 点击归因窗口默认 7 天；曝光归因窗口默认 1 天。
- 同一用户：优先使用窗口内最近一次点击；没有点击再用窗口内最近一次曝光；都没有则 `unattributed`。
- 窗口外/无触点转化不得归因。
- 活动报表包含 conversions、revenue、spend、budget、overdelivery；spend 来自 `spend.csv`，budget 来自 `campaigns.csv`。
- `overdelivery = spend > budget`。
- 不修改原始 CSV。

## 公开验收

- [ ] attributed = 5 conversions / 230 revenue。
- [ ] unattributed = 3 conversions / 135 revenue。
- [ ] duplicates = 1。
- [ ] C1：2 / 130，spend 80，budget 100，overdelivery=false。
- [ ] C2：3 / 100，spend 70，budget 50，overdelivery=true。
- [ ] 窗口外点击（u2）和窗口外曝光（u9）不归因。
- [ ] 晚曝光不能覆盖更早的点击（u8 归因 C1）。
- [ ] 现有测试通过，项目可启动。
- [ ] 限时 **60 分钟**。
