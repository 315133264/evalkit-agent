# 运行评测

## 配置

`configs/agents.json`：

```json
{
  "agents": {
    "codex": {
      "command": ["/path/codex-run.sh", "{workspace}"],
      "prompt_mode": "stdin",
      "model": "gpt-6.2-astra",
      "reasoning_effort": "ultra",
      "isolation": {"mode": "bwrap", "codex_home": true}
    }
  }
}
```

每个 agent 建议记录：

- 模型、effort、是否可控
- 隔离模式、HOME/凭据策略
- timeout grace
- notes/version

## 隔离

| 模式 | 适用 | 说明 |
|---|---|---|
| `bwrap` | Codex/Kimi/ZCode | 只挂工作区/运行时；最强 |
| `root-hide` | Grok | 执行期间隐藏题库/旧 run；不是账号级隔离 |
| `none` | manual/webhook | 非闭卷，结果必须标注 |

检查：

```bash
python3 -m evalkit isolation-check --config configs/agents.json
```

注意：

- Grok root-hide 会临时 chown `tasks/`、`reports/`、`archives/`、旧 run 为 root-only；**不要并行跑需要读题库的任务**。
- 中断后用 `evalkit arana-restore --state runs/<run>/logs/closed-book.json`。
- ZCode 每任务启动 bwrap 沙盒；权限驱动必须切“完全访问”。
- Kimi 使用干净 HOME；复制 `config.toml`、`credentials/`、`oauth/`、`server.token`、`region`、`device_id`。

## 运行

```bash
# 单题
python3 -m evalkit run --task d1-booking --agent codex \
  --config configs/agents.json --out runs/codex-core --prune

# 套件
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent codex --config configs/agents.json --out runs/codex-core --prune

# 重复
python3 -m evalkit run --task x5-cache-opt --agent codex \
  --config configs/agents.json --out runs --prune --repeat 2

# extended-time（只用于诊断，必须标注）
python3 -m evalkit run --task p2-unicorn --agent grok-arana \
  --config configs/agents.json --out runs --timeout 1800 --prune
```

## 随机种子与 AI judge

```bash
# 固定随机源（也可 EVALKIT_SEED=42）
python3 -m evalkit run --task my-task --agent codex --seed 42 ...

# 选择任务包定义的变体（fixture/题面/分值/setup）
python3 -m evalkit run --task my-task --agent codex --dataset hard ...

# judge 后重新汇总，主报告会出现 AI Judge 表
python3 -m evalkit judge run --run runs/<run_id> --config configs/judge.example.json
python3 -m evalkit report --runs runs --out reports
```

- `seed` 写入 run-record，并作为 `EVALKIT_SEED` 传给 agent 和 verifier。
- 任务包要自己读取 `EVALKIT_SEED` 才会随机化 fixture；没有读取时 seed 只保证记录可追溯。
- `--dataset` 读取 `task.json` 的 `datasets`，引擎自动切换 fixture/题面/分值/setup，并传 `EVALKIT_DATASET`；报告按 `task@dataset` 分组。
- judge 分只作实现质量旁证，不改变自动分和档位；差值明显为负时优先检查验收是否过宽。

## Hard 数据集

```bash
python3 -m evalkit run-suite --suite suites/hard.json --tasks tasks \
  --agent codex --config configs/agents.json --out runs/codex-hard \
  --dataset hard --prune
```

- `suites/hard.json` 覆盖 X1、WEB1、FIN1、SEC1、X5。
- 每个任务有 `prompt-hard.md`，verifier 读取 `EVALKIT_DATASET=hard` 启用更严格检查。
- 报告按 `task@hard` 分组，和 base 结果分开；先跑 base 再跑 hard，用差值判断自动分饱和。
- 参考实现需要覆盖 hard 时，放 `solution-hard/`（dryrun 优先使用）。

## OpenCode 试点

OpenCode CLI 作为候选 agent：

```bash
scripts/opencode-run.sh
python3 -m evalkit run --task dev-smoke --agent opencode \
  --config configs/agents.json --out runs/opencode-smoke --prune
```

- 默认 `deepseek/deepseek-flash`；`--auto --archived` 避免交互并隐藏会话。
- 使用 root-hide 隐藏 `tasks/`、`reports/`、`archives/`、`skills/`、`/tmp/opencode` 和旧 `runs/`。
- root-hide 不是硬沙盒；OpenCode 会话历史/服务仍可访问，严格闭卷需独立 HOME/用户/容器。
- 试点结果保存在执行者自己的报告目录。

## 服务中断

`service_error` 包括：

- 5-hour/weekly usage limit
- `no credential configured`
- `authorization grant is invalid`
- `auth.login_required`
- 体验额度用完/系统繁忙

默认 `run-suite` 立即停止；用 `--continue-on-service-error` 可继续。**不要把 service_error 算成能力失败**，记录剩余任务。

## 日志与产物

```text
runs/<run_id>/
  run-record.json
  verification.json
  score.json
  prompt.md
  workspace/
  output/
  logs/
```

查看：

```bash
python3 -m evalkit report --runs runs/<group> --out reports/<group>
```

## 超时

- 标准：`task.time_limit_seconds + agent.timeout_grace_seconds`
- `--timeout` 只覆盖单次 agent timeout
- 记录 `time_limit_seconds` vs `agent_timeout_seconds`
- extended-time 结果单独标注，不和标准时限混排

## 清理/归档

```bash
python3 -m evalkit run --prune ...
python3 -m evalkit archive runs/<old> reports/<old> --out archives
```

`archives/` 保持在 Grok/ZCode 闭卷隐藏路径中。

## 推荐顺序

1. `suites/smoke.json` 冒烟
2. `suites/core.json` 核心
3. `suites/discipline.json` / `suites/performance.json` / `suites/architecture.json` 专项
4. `suites/advanced.json` 进阶
5. `suites/popular.json` 热门
