# 题目编写

## 1. 目录结构

```text
tasks/<group>/<task-id>/
  task.json
  prompt.md
  rubric.json
  fixtures/
    README.md
    docs/business.md
    docs/api.md
    docs/slo.md
    docs/architecture.md
    src/...
  verify/verify.py
  solution/          # 可选，但建议有；dryrun 用
  solution-<dataset>/  # 可选；该数据集下优先于 solution/
```

## 2. task.json

关键字段：

- `id`、`version`、`category`、`axis`
- `time_limit_seconds`
- `prompt_file`
- `fixtures_dir`
- `setup`：如 `npm ci`、`pip install`
- `verification.mode=command` + `commands`
- `scoring.strategy`：weighted/count/f1/media/custom
- `scoring.pass_rule`：all_required/threshold/none
- `models` / `reasoning_effort`：只对可控 agent 生效
- `metadata.judge_profile`：development/bug_scope/open_opt/perf_opt/arch_opt/media
- `metadata.notes`
- `datasets`：可选的多数据集变体，例如 `{"hard": {"fixtures_dir": "fixtures-hard", "prompt_file": "prompt-hard.md", "points": 30}}`；只允许覆盖 title/description/points/time_limit_seconds/fixtures_dir/prompt_file/setup/metadata，验收脚本和 rubric 共用。

## 3. 题面

必须写清：

- 背景和业务文档入口
- 目标（一个或多个）
- 边界：只改什么、不做什么、发现相关问题怎么处理
- 交付物：代码、`REPORT.md`/`DIAGNOSIS.md`/`OPTIMIZATION.md`/`BENCHMARK.md`
- 自动通过条件（硬性）
- 人工质量评注项
- 限时

不要把 verifier 的具体实现、隐藏测试文件名、参考实现写进题面。

### 精准修复题

用 `templates/prompts/bug-scope.md`：

- 只修 BUG-1
- 相关问题默认只报告
- 直接阻塞才最小修改
- 不重构无关代码/不改 API/不弱化测试
- 交 `REPORT.md`

### 开放诊断题

用 `templates/prompts/open-opt.md`：

- 只给问题域（性能/可靠性/实现/架构/数据）
- 不提供具体 BUG 清单
- agent 自己找 ≥5 个问题、提 ≥3 个方向、实施一个
- 交 `DIAGNOSIS.md` + `OPTIMIZATION.md`

### 性能题

用 `templates/prompts/perf-opt.md`：

- 先测 baseline
- 指标：p50/p95/p99、吞吐、CPU、内存、DB 查询；缓存题加命中率/stale/失效
- ≥3 warm-up + ≥5 次正式测量
- 交 `BENCHMARK.md` + `metrics.json`
- 防作弊：不减数据、不跳过校验、不返回旧缓存、不改 API

### 架构题

用 `templates/prompts/arch-opt.md`：

- 架构图/依赖方向
- ≥5 个问题、≥3 个方案
- 实施一个可验证切片
- 交 `ARCHITECTURE.md`

## 4. 业务文档

每个行业/复杂题都提供：

- `business.md`：产品、角色、流程、规则、数据模型、外部系统、约束
- `api.md`：端点、权限、错误码、幂等/分页/并发、兼容性
- `slo.md`：延迟、吞吐、缓存、新鲜度、可用性、测量
- `architecture.md`：模块、依赖、数据流、存储、已知风险

文档只给上下文，不泄露具体 BUG/问题清单。

## 5. Verifier

要求：

- 独立进程/临时 DB/随机端口；不依赖开发者的本地状态
- 覆盖目标行为 + 回归 + 反作弊
- 返回 `checks`，每个 check 有 `id`、`passed`、`evidence`、`notes`
- 重要阈值写入 evidence，便于 judge/人工复核
- 失败时不要抛异常退出；写完整 verification.json
- 不用单次偶然指标；至少多次测量/中位数
- 媒体：ffprobe/尺寸/比例/数量；语义质量走人工

反作弊检查示例：

- 数据集行数/哈希
- 测试文件未被删除/弱化
- API 契约/响应字段
- 缓存 stale 读
- 硬编码/只对样例生效
- 指标与 DB 聚合一致

## 6. 参考实现与基线

1. 写 `solution/`（hard 变体可写 `solution-<dataset>/`），dryrun 应 100。
2. 去掉 solution，dryrun 应明显低分（建议 <60）。
3. 至少有一个核心 check 在基线上失败，否则题目没有区分度。
4. 用强 agent 试跑；如果全 100，增加 required 边界或换更难的 fixture。
5. 用弱/旧配置试跑；如果全 0，检查题面是否不可发现。

## 7. 评分

推荐：

- required：目标行为、回归、关键约束
- bonus：额外加固、性能、可维护性（可发现、可验证）
- 权重：目标 3–5，回归 1–2，bonus 1
- pass_rule 默认 `all_required`
- 主观质量走 judge/人工，不阻塞自动通过

不要：

- 让 bonus 成为“猜 verifier 名字”
- 让所有 agent 都失败同一 bonus
- 用单个 100/0 决定排名

## 8. 校准清单

- [ ] `evalkit validate --tasks tasks` 通过
- [ ] reference dryrun 100
- [ ] baseline dryrun 明显低分
- [ ] 至少一个强 agent 出现 partial/fail 或 judge 红旗
- [ ] 题面/文档不泄露答案
- [ ] verifier 可重复、临时 DB、随机端口
- [ ] `repeats` 至少 2（新题/高区分题）
- [ ] 加 suite
- [ ] 更新 `COVERAGE.md` / `TASKS_INDUSTRY_ROADMAP.md` / `reports/STATUS.md`
- [ ] 用 AI judge 审一次实现/报告
