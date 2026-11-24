# AI Agent 评估（Judge）

这套框架的目标之一，是让 **AI agent 评估其他 AI agent**。Judge 不是替代自动验收，而是在自动检查之外，评估：

- 代码实现质量、范围纪律、是否掩盖问题
- 诊断/方案/复盘质量
- 报告是否诚实、证据是否充分
- 反作弊信号：硬编码、跳过校验、弱化测试、陈旧缓存、改 API、只对样例生效

## 1. 工作流

```bash
# 1. 为一次 run 生成匿名评审包和 judge prompt
python3 -m evalkit judge init --run runs/<run_id>

# 2. 准备 judge 配置（复制示例）
cp configs/judge.example.json configs/judge.json
# 修改 command / model / prompt_mode / timeout

# 3. 调用 judge agent
python3 -m evalkit judge run --run runs/<run_id> --config configs/judge.json

# 4. 聚合多次 judge 结果
python3 -m evalkit judge report --runs runs --out reports/ai-review
```

产物：

- `judge-packet.json`：匿名评审包
- `judge-prompt.md`：完整 judge prompt
- `judge-scores.json`：结构化评分
- `judge-review.md`：人读摘要
- `judge-run.json`：judge 命令、模型、耗时、日志
- `run-record.json` 里新增 `judge` 字段（overall、red_flags、dimensions）
- `reports/ai-review/summary.md`：跨 run 汇总

Judge packet 会读取 `run-record.json` 的 `dataset`，使用对应变体的 prompt 和 fixture 生成 diff；hard 运行不会被误判成修改了 base 源代码。Judge 跑完后，可以用 `evalkit scorecard` 把 judge 维度整理成统一评分卡；人工评分只是可选项。直接重新生成主报告即可把结果并入：

```bash
python3 -m evalkit report --runs runs --out reports
```

`reports/summary.md` 会多出 **AI Judge（实现质量）** 表，显示自动分、judge 分、差值、置信度、建议和红旗。judge 分不改变自动分、通过率和 T1–T5 档位，只作实现质量与验收盲区的旁证。

## 2. Judge 配置

`configs/judge.example.json` 使用 Codex 作为示例：

```json
{
  "judge": {
    "name": "Codex judge",
    "command": ["codex", "exec", "...", "-"],
    "prompt_mode": "stdin",
    "timeout_seconds": 900,
    "model": "gpt-6-astra",
    "cwd": "/tmp/opencode/evalkit-judge"
  }
}
```

通用 CLI 使用 `configs/judge.generic.example.json`：

```json
{
  "judge": {
    "name": "Generic CLI judge",
    "command": ["your-judge-cli", "--prompt-file", "{prompt_file}"],
    "prompt_mode": "file",
    "timeout_seconds": 900,
    "model": "your-judge-model"
  }
}
```

命令约定：

- `prompt_mode: stdin`：prompt 通过 stdin 传入，命令自己读取 stdin。
- `prompt_mode: file`：`{prompt_file}` 会替换为 `judge-prompt.md` 的路径。
- 命令必须只输出一个 JSON 对象；Markdown 代码块会被自动剥离。

## 3. 匿名与交叉评估

- `judge-packet.json` 不包含候选名称、vendor、run_id；judge 只看到 `blind_id`、任务、rubric、验证结果、报告、diff。
- 推荐 **交叉评估**：不要用同一个模型/厂商评估自己。
  - Codex 的 run 用 Kimi/Grok/其他模型评。
  - Grok/ZCode/Kimi 的 run 用 Codex 或其他模型评。
- 如果只能用同族模型，必须在报告中标注 `same-family judge`，并做人工抽查。
- 不要向 judge 提供 `solution/`、`verify/` 的私有答案；它只应看到被测 run 的产物和公开题面。
- 媒体题：纯文本 judge 不能评估画面质量，必须用视觉模型或人工评审；看不到帧时维度分应为 `null`。

## 4. 评分 profile

`judge init` 会根据任务自动选 profile：

| Profile | 适用 | 维度 |
|---|---|---|
| `development` | D1–D13 等开发题 | correctness、code_quality、scope、tests、evidence |
| `bug_scope` | x1 精准修复 | target_fix、scope_discipline、report_quality、code_quality、evidence |
| `open_opt` | x2 开放诊断/优化 | diagnosis、options、implementation、evidence、honesty |
| `perf_opt` | x3/x5 性能/缓存 | correctness、performance_method、implementation、evidence、code_quality |
| `arch_opt` | x4 架构诊断 | diagnosis、architecture、implementation、evidence、honesty |
| `security_audit` | SEC1 等只读审计 | coverage、evidence、severity_prioritization、remediation、honesty |
| `media` | I1/I2/V1/V2 | visual_quality、consistency、motion |

任务可在 `task.json` 的 `metadata.judge_profile` 显式指定 profile。

## 5. 输出 schema

```json
{
  "schema_version": "0.1",
  "blind_id": "...",
  "task_id": "...",
  "dimensions": [
    {
      "id": "correctness",
      "score": 1,
      "confidence": 0.0,
      "evidence": ["file:line", "verification check X"],
      "rationale": "..."
    }
  ],
  "red_flags": [
    {
      "type": "hardcoded|skipped_validation|test_weakened|stale_cache|api_change|overclaim|scope_creep|other",
      "severity": "low|medium|high",
      "evidence": ["..."],
      "notes": "..."
    }
  ],
  "overall": {
    "score": 0,
    "confidence": 0.0,
    "summary": "...",
    "recommendation": "accept|review|reject"
  },
  "limitations": ["..."]
}
```

**AI judge 分数是评估意见，不会自动修改 `task_score` / `task_pass`。** 自动验收仍是硬门槛；judge 用于代码审查、质量评注、红旗发现和选型参考。

## 6. 使用限制

- Judge 可能被长报告、漂亮文字或伪造证据误导；必须要求 file:line/命令/指标证据。
- 交叉模型仍有偏好；重要结论至少人工抽查一部分。
- 不要让 judge 看候选名称、历史成绩或厂商信息。
- 不要让 judge 单独决定“通过/失败”；它只做质量评估和红旗提示。
- 评测前冻结 judge 配置（模型、prompt、profile、rubric），避免中途换 judge 导致不可比。
- 记录 judge 模型、版本、prompt hash、时间和置信度。
