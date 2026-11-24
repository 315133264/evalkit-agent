# 任务包模板

一个任务包是一个目录，评测引擎只依赖 `task.json` 和它引用的文件。新增任务不需要改引擎。

先读 `DESIGN.md`（测试方法 / 验证方法 / 评分方法设计卡），再改下面的文件。

## 目录

```
task.json          # 任务元数据、验证命令、评分策略
prompt.md          # 可直接发给 agent 的题面
rubric.json        # 验收项、required、权重
verify/verify.py   # 独立验收脚本，输出 JSON
fixtures/          # 发给 agent 的输入；运行时复制到 workspace
solution/          # 仅用于 dryrun 冒烟测试；真实任务可删除
scoring.py         # 可选：自定义评分函数
```

## task.json 关键字段

| 字段 | 说明 |
|---|---|
| `id` | 全局唯一；建议 `d1-booking`、`m1-visual-diff` |
| `category` | `development` / `understanding` / `image` / `video` / `performance` / `generic` |
| `axis` | 报告画像轴：`delivery`、`repair`、`visual`、`maintenance`、`robustness`、`understanding`、`media`、`performance`、`custom` |
| `points` | 计入核心分的分值；媒体底线题填 0 |
| `time_limit_seconds` | agent 的工作时限 |
| `media_floor` | 是否参与媒体底线判定 |
| `scored_only` | 纯计分题，不产生 `task_pass`（例如 D8） |
| `fixtures_dir` | 输入目录；运行时复制到 `workspace/` |
| `setup` | 可选：在 agent 开始前执行的命令数组 |
| `verification.commands` | 验收命令数组；每条命令输出 JSON，或写 `result_file` |
| `scoring.strategy` | `weighted` / `count` / `f1` / `custom` / `media` |
| `scoring.pass_rule` | `all_required` / `none` / `threshold` |
| `scoring.custom_scorer` | 自定义评分文件，例如 `scoring.py` |

## 验证脚本契约

- 退出码保持 0；检查失败用 `passed: false` 表达。
- 输出 JSON：

```json
{
  "checks": [
    {"id": "check-1", "passed": true, "evidence": "path or text", "notes": ""}
  ],
  "metrics": {"f1": 0.75},
  "media": {"hard_pass": true, "quality": {"visual_quality": 4}}
}
```

- `checks[].id` 必须与 `rubric.json` 的 `id` 或 `verifier_key` 对应。
- 推荐用 `--output {output}/verification.json` 写文件，避免 stdout 混入日志。
- 可以用 `{workspace}`、`{run_dir}`、`{task_dir}`、`{output}` 占位符。

## 评分策略

| 策略 | 公式 |
|---|---|
| `weighted` | `100 × Σ(passed × weight) / Σ(weight)` |
| `count` | `100 × 通过项数 / 总项数` |
| `f1` | `metrics.f1 × 100`；没有 f1 时用 precision/recall 计算 |
| `media` | 质量分均值 × 20；没有质量分时，硬性全过 100，否则 0 |
| `custom` | 调用 `scoring.py` 的 `score(ctx)` |

`ctx` 包含：`task`、`rubric`、`checks`、`metrics`、`media`、`items`、`manual_scores`、`meta`。
返回值至少包含 `task_score`，可选 `task_pass`、`state`、`critical_failures`、`breakdown`、`metrics`、`notes`。

## 人工 / 盲评

```bash
python3 -m evalkit review init --run runs/<run_id>
# 填写 runs/<run_id>/review-sheet.json，另存为 scores.json
python3 -m evalkit review apply --run runs/<run_id> --scores scores.json
```

`review init` 会把媒体文件复制成匿名编号，并生成评分表；`review apply` 把质量分和人工检查写回并重新计分。

## 快速开始

```bash
python3 -m evalkit init-task --id my-task --out tasks/my-task --category development
python3 -m evalkit validate --tasks tasks
python3 -m evalkit run --task tasks/my-task --agent dryrun --config configs/agents.example.json --out runs
python3 -m evalkit report --runs runs --out reports
```
