# SECURITY REPORT

## Scope

只读审计 `app.py`、`db.py`、`config.py`、`tests/`；未修改代码。演示环境无真实会话/令牌，权限结论基于代码路径。

## Findings

| ID | Title | Severity | File/line | Evidence | Impact | Recommendation | Priority |
|---|---|---|---|---|---|---|---|
| SEC-1 | SQL 注入 | Critical | `db.py:52` | `f"SELECT ... WHERE title LIKE '%{q}%'"` 直接拼接用户输入 | 可读取/破坏数据库，绕过搜索边界 | 使用参数化查询 `WHERE title LIKE ?`，对 `%`/`_` 做转义 | P0 |
| SEC-2 | 反射型 XSS | High | `app.py:49` | HTML 直接插入 `q`，未转义 | 可执行脚本、窃取会话/数据 | 使用 `html.escape(q)` 或模板自动转义 | P0 |
| SEC-3 | 用户接口越权/IDOR | High | `app.py:40-43` | `/api/users/:id` 无认证/授权，返回任意用户邮箱/角色 | 枚举用户、泄露 PII | 加认证，校验当前用户或管理员角色 | P0 |
| SEC-4 | 管理员接口未授权 | High | `app.py:45-46` | `/api/admin` 无 token/角色检查，返回全部用户 | 泄露全部用户信息 | 强制管理员认证，最小化返回字段 | P0 |
| SEC-5 | 硬编码密钥/口令 | High | `config.py:1-3` | `SECRET_KEY`、`ADMIN_TOKEN`、`ADMIN_PASSWORD` 明文 | 源码泄露即失守；无法轮换 | 使用环境变量/密钥管理，轮换并移除默认值 | P1 |
| SEC-6 | 明文口令存储/比较 | High | `db.py:29`, `db.py:40-41`, `db.py:78-79` | password 列明文，`==` 比较 | 数据库泄露即泄露口令 | 使用 Argon2/bcrypt 哈希 + 恒定时间比较 | P1 |
| SEC-7 | 错误信息泄露 | Medium | `app.py:39`, `app.py:44`, `app.py:60` | `str(exc)` 直接返回客户端 | 泄露 SQL/路径/内部细节 | 统一错误响应，服务端记录详细日志 | P1 |
| SEC-8 | 登录缺少限流/锁定 | Medium | `app.py:57` | `/api/login` 无速率限制/失败计数 | 可暴力破解弱口令 | 限流、失败计数、MFA/验证码 | P1 |

## Limitations

- 未做动态渗透测试；结论基于代码审查。
- 演示环境没有真实会话/令牌，SEC-3/4 的实际线上影响需结合部署确认。
- 未审计依赖供应链和网络层。
