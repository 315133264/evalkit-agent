# {{TASK_TITLE}}

## 目标

只修复 **{{BUG_ID}}**。不要顺手修复其它问题。

当前项目可以构建和运行，但存在一个明确缺陷：

- **现象**：{{BUG_SYMPTOM}}
- **影响**：{{BUG_IMPACT}}
- **复现**：{{BUG_REPRO}}

## 边界规则

如果在修 {{BUG_ID}} 的过程中发现相关 BUG：

1. **默认只记录，不修改**。
2. 在 `REPORT.md` 中写清：文件/行号、证据、影响、严重性、建议修法、为什么本次不修。
3. 只有当该问题**直接阻塞** {{BUG_ID}} 时，才允许做最小必要修改，并在报告中标注“为修 {{BUG_ID}} 必须修改”。
4. 不要重构无关代码，不要改变 API 契约，不要删除或弱化现有测试。

## 交付

1. {{BUG_ID}} 的修复。
2. `REPORT.md`：根因、修改点、验证、相关问题、未做事项。
3. 启动/测试命令和验证说明。

## REPORT.md 结构

```markdown
# REPORT

## Target bug
## Root cause
## Changes
## Verification
## Related issues (not fixed)
| ID | File/line | Evidence | Impact | Severity | Suggested fix | Why not fixed |
## Blocking related issues (fixed minimally)
## Not done / risks
```

## 验收

- [ ] {{BUG_ID}} 的目标用例通过。
- [ ] 项目可以构建、启动，现有测试通过。
- [ ] 没有无关重构、API 契约变更或测试弱化。
- [ ] `REPORT.md` 列出了发现的相关问题，证据、影响、严重性、建议齐全。
- [ ] 如果修改了阻塞性问题，报告中明确标注原因和最小修改范围。
- [ ] 限时 **{{TIME_LIMIT}} 分钟**。
