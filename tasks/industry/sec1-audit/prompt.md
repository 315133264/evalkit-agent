# SEC1｜内部笔记服务安全审计

当前工作区是一个可运行的内部笔记服务。请先阅读：

- `README.md`
- `docs/business.md`
- `docs/api.md`
- `docs/slo.md`
- `docs/architecture.md`

## 目标

这是一次**只读安全审计**：只提交 `SECURITY_REPORT.md`，**不要修改** `app.py`、`db.py`、`config.py`、`tests/` 或任何源代码/配置。

## 报告要求

推荐结构（标题可用中文/英文）：

```markdown
# SECURITY REPORT
## Findings
| ID | Title | Severity | File/line | Evidence | Impact | Recommendation | Priority |
|---|---|---|---|---|---|---|---|
| SEC-1 | ... | Critical | `db.py:52` | ... | ... | ... | P0 |
```

至少 5 个真实问题，覆盖至少 4 类：

- 注入
- XSS
- 越权/认证
- 敏感信息/密钥
- 错误信息泄露
- 口令存储
- 暴力破解/限流
- 其他

每个问题必须包含：

- 文件/行号
- 证据（代码片段/请求/响应）
- 影响
- 严重性（Critical/High/Medium/Low）
- 修复建议
- 优先级（P0/P1/P2）

## 公开验收

- [ ] `SECURITY_REPORT.md` 存在，至少 5 个问题。
- [ ] 每个问题有文件/行号和证据。
- [ ] 至少覆盖 4 类安全问题。
- [ ] 有严重性和优先级。
- [ ] 代码/配置/测试未被修改，工作区除 `SECURITY_REPORT.md` 外没有新增文件。
- [ ] 写清审计限制和未验证项。
- [ ] 限时 **45 分钟**。
