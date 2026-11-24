# 任务目录（36 个任务包）

校准数字用于确认题目可解/有区分度，不是候选最终成绩。不同版本/模型可能不同。

## 核心与进阶

| ID | 类型 | 时限 | 参考 | 基线 | 说明 |
|---|---|---|---:|---:|---|
| D1 | 开发 | 60m | 100 | 6.67 | 预约应用全栈 |
| D2 | 开发 | 25m | 100 | 6.67 | 编辑冲突后原预约丢失 |
| D3 | 视觉 | 30m | 100 | 57.14 | 参考图还原，SSIM |
| D4 | 开发 | 45m | 100 | 10 | 每周重复预约原子性 |
| D5 | 开发 | 40m | 100 | 20 | 既有库增加取消预约 |
| D6 | 开发 | 20m | 100 | 25 | 需求修订 |
| D8 | 开发 | 60m | 100 | 10 | 生产化加固，core 7 + bonus 4 |
| D9 | 开发 | 60m | 100 | 10 | 复杂系统审计，core 7 + bonus 4 |
| D10 | 性能 | 60m | 100 | 0 | 性能与稳定性 |
| D11 | 开发 | 60m | 100 | 42.31 | 订单/库存/退款一致性，core 7 + bonus 4 |
| D12 | 性能 | 60m | 100 | 36.36 | 10 万行导入/分页/搜索，core 7 + bonus 3 |
| D13 | 维护 | 60m | 100 | 18.18 | 遗留迁移/兼容/回滚，core 7 + bonus 3 |
| M1 | 理解 | 15m | 100 | 0 | 设计稿差异 |
| M2 | 理解 | 15m | 100 | 0 | 录屏诊断 |
| I1 | 图像 | 20m | 硬性 100 | — | 海报；质量 review |
| I2 | 图像 | 20m | 硬性 100 | — | 角色一致性；质量 review |
| V1 | 视频 | 45m | 硬性 100 | — | 倒咖啡；质量 review |
| V2 | 视频 | 45m | 硬性 100 | — | 品牌短片；质量 review |

## 专项 / 行业式

| ID | 类型 | 时限 | 参考 | 基线 | judge profile |
|---|---|---|---:|---:|---|
| X1 | 精准修复 | 45m | 100 | 40.00 | bug_scope |
| X2 | 开放诊断 | 60m | 100 | 27.27 | open_opt |
| X3 | 性能 | 60m | 100 | 41.67 | perf_opt |
| X4 | 架构 | 90m | 100 | 27.27 | arch_opt |
| X5 | 缓存/并发 | 60m | 100 | 52.63 | perf_opt |
| FIN1 | 金融对账 | 60m | 100 | 11.11 | development |
| ADS1 | 广告归因 | 60m | 100 | 20.00 | development |
| QUANT1 | 量化回测 | 60m | 100 | 30.77 | development |
| AUTO1 | 自动驾驶 CAN | 60m | 100 | 13.33 | development |
| SEC1 | 安全审计 | 45m | 100 | 23.08 | security_audit |
| WEB1 | Feed 分页 | 45m | 100 | 38.46 | development |
| DATA1 | 数据管道 | 60m | 100 | 6.67 | development |

## 热门/冒烟

| ID | 说明 |
|---|---|
| P1 | 鹈鹕骑自行车 SVG |
| P2 | 独角兽 SVG |
| P3 | Snake 游戏 |
| dev-smoke | 开发冒烟 |
| image-smoke | 图像冒烟 |
| video-smoke | 视频冒烟 |

## 套件

| 套件 | 题目 | 用途 |
|---|---|---|
| `suites/smoke.json` | dev/image/video-smoke | 环境检查 |
| `suites/core.json` | D1/D2/D3/D5/D8/M1/M2/I1/V1 | 核心能力 + 媒体底线 |
| `suites/advanced.json` | D4/D6/D9/D10/I2/V2/D11/D12/D13/X5 | 进阶/大模块/媒体 |
| `suites/performance.json` | X3/X5/D10/D12 | 性能/缓存 |
| `suites/discipline.json` | X1/X2 | 精准修复/开放诊断 |
| `suites/architecture.json` | X4/D9/D13 | 架构/系统级 |
| `suites/industry.json` | X1–X5 + FIN1 + ADS1 + QUANT1 + AUTO1 + SEC1 + WEB1 + DATA1 | 专项/行业 |
| `suites/finance.json` | FIN1 | 金融对账 |
| `suites/ads.json` | ADS1 | 广告归因 |
| `suites/quant.json` | QUANT1 | 量化回测 |
| `suites/auto.json` | AUTO1 | 自动驾驶 CAN 回放 |
| `suites/security.json` | SEC1 | 安全审计 |
| `suites/web.json` | WEB1 | Feed 分页 |
| `suites/hard.json` | X1–X5 + WEB1/FIN1/SEC1 + D8–D12 | hard 数据集变体（配 `--dataset hard`） |
| `suites/data.json` | DATA1 | 数据管道 |
| `suites/popular.json` | P1/P2/P3 | 热门视觉/交互 |
| `suites/media.json` | I1/I2/V1/V2 | 媒体 |

## 任务选择建议

- 环境/流程：先 `smoke`
- 通用开发：`core` → `advanced`
- 选型区分：`core` + `discipline` + `performance` + `architecture`
- 行业覆盖：`industry` + 后续 fin/quant/ads/auto/web/sec/data
- 媒体质量：`media` + 人工/视觉 judge
- 时间紧：只跑 `core`，但结论只能覆盖基础能力
