# V1 正式运行计划

日期：2026-11-18

## 1. 冻结配置

| 候选 | 模型 | Effort | 隔离 | 备注 |
|---|---|---|---|---|
| Codex | `gpt-6.2-astra` | `ultra` | bwrap + 临时 CODEX_HOME | CLI `codex-cli 0.169.1`；dev-smoke 已通过 |
| Grok Bot | 产品默认，不指定 | `max`（提示词间接） | Arana webhook job + root-hide | 模型不可控，记录 `product_default` |
| Kimi Code | `kimi-code/k3.1-pro` | `max` | bwrap + 干净 HOME | 夜间/凌晨跑，避开周配额高峰 |
| ZCode | 编码 `GLM-5.3`；视觉/媒体 `GLM-5.3-Flash` | `max` | bwrap 沙盒 | 夜间/凌晨跑；确认额度和视频资源 |

任务版本：以当前 `tasks/` 为准；运行记录会写 `input_manifest_sha256`。

## 2. 运行顺序

### 第一阶段：Codex

1. Codex core 9 题
2. Codex hard 13 题

### 第二阶段：Grok Bot

3. Grok core 9 题
4. Grok hard 13 题

### 第三阶段：夜间窗口

5. Kimi core 9 题（00:00–06:00）
6. ZCode core 9 题（00:00–06:00）
7. 额度允许时，下一夜间窗口跑 Kimi/ZCode hard

> Codex/Grok 白天跑；Kimi/ZCode 放晚上或凌晨，避免配额高峰和桌面 UI 占用。

## 3. 套件与命令

输出目录统一为 `runs-v1/`。

```bash
# Codex core
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent codex --config configs/agents.json \
  --out runs-v1/codex-core --seed 42 --prune

# Codex hard
python3 -m evalkit run-suite --suite suites/hard.json --tasks tasks \
  --agent codex --config configs/agents.json \
  --out runs-v1/codex-hard --dataset hard --seed 42 --prune

# Grok core
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent grok-arana --config configs/agents.json \
  --out runs-v1/grok-core --seed 42 --prune

# Grok hard
python3 -m evalkit run-suite --suite suites/hard.json --tasks tasks \
  --agent grok-arana --config configs/agents.json \
  --out runs-v1/grok-hard --dataset hard --seed 42 --prune

# Kimi core（夜间）
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent kimi --config configs/agents.json \
  --out runs-v1/kimi-core --seed 42 --prune

# ZCode core（夜间）
scripts/zcode-ui-start.sh
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent zcode --config configs/agents.json \
  --out runs-v1/zcode-core --seed 42 --prune
```

## 4. 运行规则

- 默认 `run-suite` 遇到第一个 `service_error` 立即停止；记录错误和剩余任务。
- 配额/登录/网络中断不算能力失败；恢复后从剩余任务继续。
- 每个任务用 `--prune` 清理 `node_modules`/大缓存。
- `--seed 42` 用于第一轮；后续重复轮换 seed。
- 同一时间只跑一个候选，避免 CPU/端口/磁盘互相干扰。
- Grok/OpenCode 的 root-hide 在 agent 调用期间会临时隐藏 `tasks/`、`reports/`、`runs-v1/`；不要在运行中改题、写报告或重新验收。等当前 agent call 结束后再操作。
- 性能题单独确认机器负载；不与其它 agent 并行跑。
- 每批完成后跑 judge + scorecard，不把 judge 分混入自动分。

## 5. 第一轮统计口径

- 第一轮：`repeats=1`，用于筛掉明显问题和确认配额/流程。
- 第二轮：核心题 `repeats=2–3`，报告 median/min/max/pass rate。
- hard 题：第一轮先跑 1 次；如果差异小，再对关键题重复。
- 媒体质量：自动硬性规格通过后，人工评注可选；不阻塞自动分。

## 6. 当前状态（2026-11-22）

- 四家均完成全量 22 题（core 9 + hard 13）。
- Codex：D10 修正后 100，X5 80（3 次 80/95/95，2/3 通过）；T5 已确认。
- Kimi：hard 13/13，11 题 100（含 X2）、D11 96.15、X5 95；T5 已确认。X2 原 81.82 是 verifier 假阴性，已修正重验。
- Grok：D3 78.57、SEC1 92.86、D11 96.15、X5 95；T5 暂定（T1 未过）。
- ZCode：hard 13/13，D10/X3 100、D9 95、D11 96.15、SEC1 92.86、X5 70；core D3 78.57、D5 66.67、M1 timeout；T5 暂定（T1/T2 未过）。
- Judge/scorecard：86 个标准 run 已评审；Codex 88.14 / Kimi 82.57 / Grok 76.82 / ZCode 71.76；quality 89.0 / 82.0 / 75.7 / 70.3。
- 报告：`reports/v1/final/summary.md`、`reports/v1/final/conclusion.md`、`reports/v1/final/tiers/tiers.md`、`reports/v1/quality-summary.md`、`reports/v1/ai-review/summary.md`、`reports/v1/stability.md`。
- 基线备份：`reports/v1/final-4x9-baseline/`、`reports/v1/final-78run-kimi-quota/`、`reports/v1/final-84run-kimi18/`。

## 7. 失败处理

- `service_error`：停止当前 suite，记录剩余任务；不要算能力失败。
- `invalid_evaluator`：先修 verifier/环境，再重跑该任务。
- `timeout`：记录为能力/稳定性信号；不要偷偷改时限。
- 发现题面歧义：先暂停该题，修题面/验收，再重跑；不要用有歧义的结果做结论。

## 7.1 自动推进

- 脚本：`scripts/v1_auto.sh`
- 当前阶段：等待 Grok core 结束
- 之后自动：修 X2/X4 解析器 → 重验 Codex X2/X4 → 汇总 Codex/Grok core → Grok hard → 夜间 Kimi/ZCode core
- 进度日志：`/tmp/v1-auto.log`；完成后复制到 `runs-v1/auto.log`
- 运行时每 30 分钟写一次阶段状态；不会在 root-hide 期间改题或写报告

## 8. 报告

每批完成后：

```bash
python3 -m evalkit report --runs runs-v1 --out reports/v1
python3 -m evalkit judge report --runs runs-v1 --out reports/v1/ai-review
python3 -m evalkit scorecard --run runs-v1/<run_id>
```

最终报告包含：

- 自动分/通过率
- 维度分和 T1–T5 档位
- AI judge 分/差值/红旗
- scorecard 硬指标 + AI 维度 + 可选人工评分
- 失败模式、配额中断、隔离模式
- 统计重复和限制
