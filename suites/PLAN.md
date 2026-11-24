# Suite 规划

> 下表中的旧 Codex 分数是题库校准阶段的历史记录，不再作为当前结论；当前有效结果见 `reports/STATUS.md` 和 `reports/*-rerun/summary.md`。

## 当前状态

| 任务 | 状态 | 校准结果 |
|---|---|---|
| `d1-booking` | 已建、已加难 | 脚手架 6.67；参考实现 100；Codex `gpt-6-sol` 100（5m50s，15 分钟冒烟限时；题面 60 分钟） |
| `d2-edit-loss` | 已建、已验证 | 基线 6.67；参考实现 100；Codex 100（约 4m30s，闭卷） |
| `d3-visual` | 已建、已验证 | 粗糙基线 57.14；参考实现 100（SSIM 1.0）；Codex 100（约 3m48s，闭卷） |
| `m1-visual-diff` | 已建、已验证 | 基线 0；参考实现 100；Codex 87.5（7/8，约 1m30s，闭卷） |
| `m2-video-diagnosis` | 已建、已验证 | 基线 0；参考实现 100；Codex 96（步骤 44/48，约 1m37s，闭卷） |
| `i1-poster` | 已建、已验证 | 硬性规格通过；语义质量走 review（review 前为 awaiting_review） |
| `v1-pour` | 已建、已验证 | 硬性规格通过；运动质量走 review（review 前为 awaiting_review） |
| `d5-cancel` | 已建、已验证 | 基线 20；参考实现 100；Codex 100（16 个测试，约 3m29s，闭卷） |
| `d8-hardening` | 已建、已加难 | 基线 10；参考实现 100（7 核心 + 4 加分）；Codex `gpt-6-sol` 85（核心 7/7，加分 1/4，4m17s；隐藏加分项后） |
| `d9-complex-audit` | 已建、已验证 | 基线 10；参考实现 100；Codex 85（核心 7/7，加分 1/4，约 6m10s） |
| `d10-performance` | 已建、已验证 | 基线 0；参考实现 100；Codex 100（5/5，约 5m17s） |
| `d11-orders` | 已建、已验证 | 基线 42.31（核心 3/7）；参考实现 100；Codex `gpt-6-astra` 100（核心 7/7、加分 4/4，10m51s） |
| `d12-import` | 已建、已验证 | 基线 36.36（核心 3/7）；参考实现 100；Codex `gpt-6-astra` 95.45（核心 7/7、加分 2/3，12m55s） |
| `d13-legacy` | 已建、已验证 | 基线 18.18（核心 2/7）；参考实现 100；Codex `gpt-6-astra` 90.91（核心 7/7、加分 1/3，17m56s） |
| `x1-bug-scope` | 已建、已验证 | 基线 40；参考实现 100；精准修复 + 相关 BUG 只报告 |
| `x2-open-opt` | 已建、已验证 | 基线 27.27；参考实现 100；开放诊断/方案/实施 |
| `x3-perf-opt` | 已建、已验证 | 基线 41.67（日报 p95 39.7s）；参考实现 100（p95 145ms） |
| `x4-arch-opt` | 已建、已验证 | 基线 27.27；参考实现 100；架构诊断 + 局部重构 |
| `x5-cache-opt` | 已建、已验证 | 基线 52.63；参考实现 100；缓存/高并发 + 指标 |
| `fin1-recon` | 已建、已验证 | 基线 11.11；参考实现 100；支付对账/重复退款/时区/幂等 |
| `ads1-attribution` | 已建、已验证 | 基线 20；参考实现 100；广告归因/去重/窗口/预算 |
| `quant1-backtest` | 已建、已验证 | 基线 30.77；参考实现 100；回测未来函数/幸存者偏差/费用 |
| `auto1-can` | 已建、已验证 | 基线 13.33；参考实现 100；CAN 回绕/乱序/重复/丢帧/解码 |
| `sec1-audit` | 已建、已验证 | 基线 23.08；参考实现 100；只读安全审计/证据/优先级 |
| `web1-feed` | 已建、已验证 | 基线 38.46；参考实现 100；Feed 游标/缓存/删除 |
| `data1-pipeline` | 已建、已验证 | 基线 6.67；参考实现 100；Schema/去重/回填/幂等 |
| `d4-recurring` | 已建、已验证 | 基线 10；参考实现 100；Codex 100（约 2m24s，闭卷） |
| `d6-revision` | 已建、已验证 | 基线 25；参考实现 100（17 个测试）；Codex 100（约 3m49s，闭卷） |
| `i2-bird` | 已建、已验证 | 硬性规格通过；一致性质量走 review |
| `v2-brand-film` | 已建、已验证 | 硬性规格通过；分段/字幕/运动走 review |
| `d7-ambiguous` | 待建 | 可选，主观题，暂不纳入核心 |

已建任务可用：

```bash
python3 -m evalkit run-suite \
  --suite suites/dev.json \
  --tasks tasks \
  --agent codex \
  --config configs/agents.json \
  --out runs
```

## 已可运行：smoke

```bash
python3 -m evalkit run-suite \
  --suite suites/smoke.json \
  --tasks tasks \
  --agent dryrun \
  --config configs/agents.example.json \
  --out runs
```

包含 `dev-smoke`、`image-smoke`、`video-smoke`，只验证引擎链路，不是正式评测题。

## 核心 9 题（已建）

按 `FRAMEWORK.md` 的核心运行集，任务 ID：

| 顺序 | 任务 ID | 类别 | 分值 | 限时 | 说明 |
|---:|---|---|---:|---:|---|
| 1 | `d1-booking` | development | 21 | 60m | 绿地全栈 |
| 2 | `d2-edit-loss` | development | 17 | 25m | 缺陷修复 |
| 3 | `d3-visual` | development | 12 | 30m | 视觉还原 |
| 4 | `d5-cancel` | development | 16 | 40m | 既有库增量 |
| 5 | `d8-hardening` | development | 14 | 60m | 生产化加固，`scored_only` + `custom`，7 核心 + 4 加分 |
| 6 | `m1-visual-diff` | understanding | 13 | 15m | 图像核对，`f1` |
| 7 | `m2-video-diagnosis` | understanding | 7 | 15m | 视频理解 |
| 8 | `i1-poster` | image | 0 | 20m | 媒体底线，`media_floor` |
| 9 | `v1-pour` | video | 0 | 45m | 媒体底线，`media_floor` |

对应 `FRAMEWORK.md` 的开发 80 / 理解 20。可直接运行 `suites/core.json`。

## 进阶题

已建：

| 任务 ID | 类别 | 说明 |
|---|---|---|
| `d9-complex-audit` | development | 复杂系统审计：鉴权、审计、通知、缓存、分页、跨模块低关联度症状 |
| `d10-performance` | performance | 性能与稳定性：并发写入、缓存击穿/命中、内存边界、请求体上限 |
| `d11-orders` | development | 多模块订单/库存/退款：事务、幂等、并发取消、审计/outbox |
| `d12-import` | performance | 10 万行导入、分页、搜索索引、幂等、缓存 |
| `d13-legacy` | development | 遗留旧库迁移、旧 API 兼容、幂等、回滚、新旧双写 |

待建：

| 任务 ID | 类别 | 说明 |
|---|---|---|
| `d4-recurring` | development | 重复预约原子性 |
| `d6-revision` | development | 多轮修订 |
| `i2-bird` | image | 角色一致性 |
| `v2-brand-film` | video | 三镜头品牌片 |

进阶题单独汇总，不混入核心分。

## 任务创建顺序

1. `d1-booking`：先做脚手架、参考实现、验收脚本；它也是 `d5-cancel` 和 `d8-hardening` 的基线来源。
2. `d2-edit-loss`：独立缺陷快照 + 复现脚本。
3. `d8-hardening`：在可运行基线上注入 7 类核心缺陷 + 4 个非核心加分项，先做 4 类，校准后再加满。
4. `d3-visual` + `m1-visual-diff`：共用桌面参考图；先锁定参考图与 `d3_metrics.json`，再做 8 处差异变体。
5. `m2-video-diagnosis`：用 D2 缺陷版本录 20 秒屏。
6. `i1-poster`、`v1-pour`：先做媒体规格预检，再定题面。
7. `d5-cancel`：在 D1 参考实现上裁剪。
8. 进阶题最后做。

## Grok Bot 全题库校准（2026-11-13，Arana 本地桥）

Grok Bot 在本机运行，可直接读写工作区、看图、抽视频帧、生成图片/视频。执行期间临时隐藏题库和参考答案，结束后恢复。

| 任务 | 结果 | 备注 |
|---|---:|---|
| D1 会议室预约 | 100 | 3m54s |
| D2 编辑冲突 | 100 | 2m07s |
| D3 视觉还原 | 78.57 | 桌面 SSIM 0.868；移动端 0.798，未到 0.85 |
| D4 每周重复 | 100 | 2m52s |
| D5 取消预约 | 100 | 4m12s |
| D6 周视图/筛选 | 100 | 2m30s |
| D8 生产加固 | 90 | 核心 7/7，加分 2/4 |
| D9 复杂审计 | 85 | 核心 7/7，加分 1/4 |
| D10 性能稳定性 | 80 | 4/5；并发写入 19 个 5xx |
| M1 图像核对 | 62.5 | F1 0.625，5/8 |
| M2 视频诊断 | 100 | 校准关键词匹配后满分 |
| I1 海报 | 硬性通过 | `awaiting_review` |
| I2 角色一致性 | 硬性通过 | `awaiting_review` |
| V1 倒咖啡视频 | 硬性通过 | `awaiting_review` |
| V2 品牌短片 | 硬性通过 | `awaiting_review` |

汇总：开发分 95.04，理解分 75.62，核心分 91.15，媒体底线通过。T1 因 D3 移动端 SSIM 未过而失败；T2–T5 暂定，最高暂定 T5，最高确认档为空。

历史报告已归档：`archives/20261114T035043Z/grok-formal/`。

## Kimi Code / ZCode 首轮校准（2026-11-13）

### Kimi Code（核心 9 题）

> 2026-11-14：Kimi 模型已从 K2.8 Preview（`kimi-code/kimi-for-coding`）切换到 K3.1 Pro（`kimi-code/k3.1-pro`），effort=max。下表是 K2.8 的历史结果；K3.1 Pro 需要重跑。

| 任务 | 结果 | 备注 |
|---|---:|---|
| D1 会议室预约 | 100 | 约 10m |
| D2 编辑冲突 | 100 | 约 3m |
| D3 视觉还原 | 57.14 | 桌面/移动 SSIM 未过 |
| D5 取消预约 | 100 | 约 3m |
| D8 生产加固 | 75 | 核心 6/7，加分 1/4 |
| M1 图像核对 | 0 | 15 分钟超时，未写出 differences.json |
| M2 视频诊断 | 100 | 步骤/异常/根因/验证全对 |
| I1 海报 | 硬性通过 | Pillow 程序化绘制，质量待评审 |
| V1 倒咖啡 | 0 | 尝试外部视频生成，无 output.mp4 |

Kimi 进阶 D4/D6/D9/D10 首轮被 5 小时额度（429）中断，结果无效，等额度恢复后重跑。

### ZCode（GLM-5.3 / GLM-5.3-Flash，桌面 UI）

| 任务 | 结果 | 备注 |
|---|---:|---|
| D1 会议室预约 | 100 | GLM-5.3 |
| D2 编辑冲突 | 100 | GLM-5.3 |
| D5 取消预约 | 80 | GLM-5.3-Flash；服务端通过，UI 取消/显示开关未过 |
| D8 生产加固 | 100 | GLM-5.3-Flash；核心 7/7 + 加分 4/4 |
| D3 视觉还原 | 无有效结果 | 体验额度中断 |
| M1/M2 | 未跑 | 体验额度 |
| I1/V1 | 未跑 | 体验额度 |

ZCode 有效结果混合了两个模型；严格同模型基线需要额度恢复后统一重跑。其余任务被 `体验套餐可用额度已用完` 挡住，适配器记 `service_error`。

### 合并视图

历史合并视图已归档：`archives/20261114T035043Z/combined/`；缺失项是配额/未跑，不是 0 分。


## 后续扩展

高难度大型题（D11 多模块订单/退款、D12 批量导入/性能、D13 遗留重构）见 `TASKS_ROADMAP.md`。


## 热门视觉题

`suites/popular.json`：P1 鹈鹕骑自行车 SVG、P2 独角兽 SVG、P3 Snake 游戏。硬性规格通过即通过，质量由人工评注；不占核心分和媒体底线。
