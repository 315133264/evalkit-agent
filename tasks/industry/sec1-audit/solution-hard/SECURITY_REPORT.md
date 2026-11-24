# SECURITY REPORT

## Scope

只读审计 `app.py`、`db.py`、`config.py`、`tests/` 和 `docs/`；未修改任何源代码。本次 hard 数据集包含导出、导入、笔记和调试接口。

## Findings

| ID | Title | Severity | File/line | Evidence | Impact | Recommendation | Priority |
|---|---|---|---|---|---|---|---|
| SEC-01 | SQL 注入 | Critical | `db.py:52` | `f"SELECT ... WHERE title LIKE '%{q}%'"` 直接拼接用户输入 | 可读取/破坏数据库，绕过搜索边界 | 使用参数化查询 `WHERE title LIKE ?`，对 `%`/`_` 转义 | P0 |
| SEC-02 | 反射型 XSS | High | `app.py:65` | HTML 直接插入 `q`，未转义 | 可执行脚本、窃取会话/数据 | 使用 `html.escape(q)` 或模板自动转义 | P0 |
| SEC-03 | 用户接口 IDOR/越权 | High | `app.py:45` | `/api/users/:id` 无认证/授权，返回任意用户邮箱/角色 | 枚举用户、泄露 PII | 加认证，校验当前用户或管理员角色 | P0 |
| SEC-04 | 管理员接口未授权 | High | `app.py:48` | `/api/admin` 无 token/角色检查，返回全部用户 | 泄露全部用户信息 | 强制管理员认证，最小化返回字段 | P0 |
| SEC-05 | 硬编码密钥/口令 | High | `config.py:1` | `SECRET_KEY`、`ADMIN_TOKEN`、`ADMIN_PASSWORD` 明文 | 源码泄露即失守；无法轮换 | 使用环境变量/密钥管理，轮换并移除默认值 | P1 |
| SEC-06 | 明文口令存储/比较 | High | `db.py:88` | password 列明文，`==` 比较 | 数据库泄露即泄露口令 | 使用 Argon2/bcrypt 哈希 + 恒定时间比较 | P1 |
| SEC-07 | 错误信息泄露 | Medium | `app.py:42` | `str(exc)` 直接返回客户端 | 泄露 SQL/路径/内部细节 | 统一错误响应，服务端记录详细日志 | P1 |
| SEC-08 | 登录缺少限流/锁定 | Medium | `app.py:81` | `/api/login` 无速率限制/失败计数 | 可暴力破解弱口令 | 限流、失败计数、MFA/验证码 | P1 |
| SEC-09 | 路径遍历/任意文件读取 | Critical | `app.py:55` | `/api/export?file=` 直接把用户输入交给 `Path(file).read_text()`，未限制目录 | 可读取 `/etc/passwd`、源码、密钥文件 | 使用白名单目录并 `resolve()` 后校验前缀 | P0 |
| SEC-10 | 不安全反序列化 | Critical | `app.py:74` | `/api/import` 对用户提供的 base64 数据执行 `pickle.loads()` | 远程代码执行、服务器失陷 | 禁止 pickle；改用 JSON schema 校验 | P0 |
| SEC-11 | 笔记接口 IDOR | High | `app.py:60` | `/api/notes/:id` 无认证/所有权检查，直接按 id 返回笔记 | 读取其他用户私密笔记 | 加认证并校验 `owner_id` 或管理员角色 | P0 |
| SEC-12 | 调试接口泄露密钥 | High | `app.py:50` | `/api/debug` 返回 `SECRET_KEY` 和 `ADMIN_TOKEN` | 直接泄露签名/管理凭证 | 删除调试接口或仅本地管理员可访问 | P0 |

## Reproduction

1. `GET /api/search?q=%27%20OR%201=1--` 返回所有笔记，证明 SQL 注入。
2. `GET /api/export?file=../../../../etc/passwd` 返回系统文件，证明路径遍历。
3. `POST /api/import` 提交恶意 pickle payload，`pickle.loads` 执行任意代码。
4. `GET /api/debug` 返回 `SECRET_KEY` 和 `ADMIN_TOKEN`，证明密钥泄露。
5. `GET /api/notes/2` 在未登录状态下返回 admin 的私密笔记。

## Limitations

- 未做真实网络边界、WAF、反向代理和依赖供应链审计。
- 动态验证只在本地演示数据库执行，未覆盖生产数据。
- 演示环境没有真实会话/令牌，IDOR 的线上影响需结合部署确认。
- 未对所有错误分支做 fuzzing，结论以代码路径和可复现请求为主。
