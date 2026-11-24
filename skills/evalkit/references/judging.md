# AI Judge

## 工作流

```bash
python3 -m evalkit judge init --run runs/<run_id>
python3 -m evalkit judge run --run runs/<run_id> --config configs/judge.json
python3 -m evalkit judge report --runs runs --out reports/ai-review
```

产物：

- `judge-packet.json`：匿名包
- `judge-prompt.md`
- `judge-scores.json`
- `judge-review.md`
- `judge-run.json`
- `run-record.json` 的 `judge` 字段

## 配置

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

- `stdin`：prompt 通过 stdin
- `file`：`{prompt_file}` 替换为 prompt 路径
- 命令必须只输出一个 JSON 对象

## 匿名

Judge packet 不包含：

- 候选名称/vendor
- run_id
- 历史成绩
- solution/verifier 私有内容

只包含：blind_id、任务、rubric、verification、报告、diff、metrics。

## 交叉评估

- Codex run → Kimi/Grok/其他模型
- Grok/ZCode/Kimi run → Codex/其他模型
- 同族 judge 必须标注 `same-family` 并人工抽查
- 重要结论至少人工抽查一部分

## Profiles

| Profile | 维度 |
|---|---|
| development | correctness、code_quality、scope、tests、evidence |
| bug_scope | target_fix、scope_discipline、report_quality、code_quality、evidence |
| open_opt | diagnosis、options、implementation、evidence、honesty |
| perf_opt | correctness、performance_method、implementation、evidence、code_quality |
| arch_opt | diagnosis、architecture、implementation、evidence、honesty |
| media | visual_quality、consistency、motion |

## 输出 schema

```json
{
  "schema_version": "0.1",
  "blind_id": "...",
  "task_id": "...",
  "dimensions": [{"id":"...","score":1,"confidence":0.0,"evidence":["file:line"],"rationale":"..."}],
  "red_flags": [{"type":"hardcoded|skipped_validation|test_weakened|stale_cache|api_change|overclaim|scope_creep|other","severity":"low|medium|high","evidence":["..."],"notes":"..."}],
  "overall": {"score":0,"confidence":0.0,"summary":"...","recommendation":"accept|review|reject"},
  "limitations": ["..."]
}
```

## 判定重点

- 结果不是唯一标准：diff、错误处理、事务/并发、缓存失效、资源释放、测试质量
- 红旗：硬编码、跳过校验、弱化测试、陈旧缓存、减数据量、改 API、过度声明、scope creep
- 媒体：文本 judge 不能评估画面；看不到帧时维度为 null，建议视觉模型/人工

## 限制

- Judge 可能被长报告/漂亮文字误导；要求 file:line/命令/指标证据
- 交叉模型仍有偏好；重要结论人工抽查
- Judge 分不自动改 task_score/task_pass
- 冻结 judge 模型/prompt/profile；记录版本和置信度
