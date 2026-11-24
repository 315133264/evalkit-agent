# D9｜复杂预约系统审计（设计卡）

**定位：** D8 之上的难度层。不是“再修 6 个明显 bug”，而是给一个 25–35 个文件、有鉴权、审计、通知、搜索、分页和管理端的项目，只给用户现象，不给根因。

**限时：** 60 分钟。**计分：** 7 个核心 × 10 分 + 4 个加分 × 5 分 + 基础 10 分，上限 100；构建/测试/正常流程为门槛。

---

## 1. 为什么更难

| D8 | D9 |
|---|---|
| 10–15 个文件 | 25–35 个文件，3 层（路由 / service / repository） |
| 现象直接对应一个文件 | 现象跨 2–4 个模块，可能由事务、缓存、事件、游标、权限任意一个引起 |
| 题面列出 6 类问题 | 题面只给用户反馈，根因和现象关联度低 |
| 单进程、同步 SQLite | 有 session、后台通知 worker、审计事件、缓存字段 |
| 触发条件直接 | 需要特定数据顺序、并发、分页边界或权限组合才能复现 |

核心原则：**现象是用户能看到的，根因是代码里的；同一个现象至少有 2 个合理怀疑方向。**

---

## 2. 参考项目

不直接 fork，参考它们的领域模型和工程结构：

- [Cal.com](https://github.com/calcom/cal.com)：预约、可用性、时区、团队/权限的领域复杂度。
- [Outbox pattern](https://microservices.io/patterns/data/transactional-outbox.html)：预约写入与通知发送的原子性。
- [graphile/worker](https://github.com/graphile/worker)：后台任务/通知 worker 的失败与重试思路。
- [casbin/casbin](https://github.com/casbin/casbin)：角色与资源级权限的建模方式。
- [better-sqlite3](https://github.com/WiseLibs/better-sqlite3)：事务、索引、WAL 的使用方式。

只借鉴结构和模式，不引入它们的完整依赖；D9 仍用 React + TypeScript + Express + SQLite，保证可离线运行。

---

## 3. 项目结构

```
src/
  server/
    index.ts                 # 路由装配
    auth.ts                  # session、用户、角色
    rooms.ts                 # 会议室、管理员改名
    bookings.ts              # 创建/取消/查询
    audit.ts                 # 审计事件
    notifications.ts         # outbox + worker
    search.ts                # 搜索
    pagination.ts            # 游标分页
    cache.ts                 # 会议室名称缓存
    db.ts
  client/
    App.tsx                  # 用户预约页
    Admin.tsx                # 管理员：改名、审计、通知
    Login.tsx
    api.ts
  shared/types.ts
tests/
  normal-flow.test.ts
  permissions.test.ts
```

数据表：`users`、`sessions`、`rooms`、`bookings`、`audit_events`、`notification_outbox`。

---

## 4. 七个核心故障

题面只给“现象”，不写“根因”。

| ID | 用户现象 | 真实根因 | 复现条件 | 验收 |
|---|---|---|---|---|
| D9-1 | 偶尔出现两条一样的预约 | `Idempotency-Key` 记录与 booking 插入不在同一事务；并发重试都查不到 key | 两个并发请求同 key、不同 payload | 只产生一条；第二次返回第一次结果或冲突 |
| D9-2 | 取消后有时收不到通知 | outbox 写入在 booking 事务之外；worker 先标记 sent 再发送 | 取消后立即查 outbox / 模拟发送失败 | 取消与 outbox 原子；失败可重试 |
| D9-3 | 审计记录偶尔少一条 | 审计事件在响应后 `setImmediate` 写入；取消路径没有记录 | 取消预约后查审计 | 创建/取消都有审计，且与业务同事务 |
| D9-4 | 管理员改名后部分页面还是旧名字 | `bookings.room_name` 是冗余缓存；改名只更新 `rooms` | 先建预约，再改名，再看列表 | 列表显示新名字；或改为 join 查询 |
| D9-5 | 翻页时偶尔漏一条 | 游标只用 `start_time > cursor`，开始时间相同的记录没有 ID tie-breaker | 造 3 条相同 `start_time`，逐页取 | 所有记录恰好出现一次 |
| D9-6 | 普通用户偶尔能取消别人的预约 | 取消接口只校验登录，不校验 `booking.user_id` | 用户 A 登录，取消用户 B 的预约 | 非本人/非管理员返回 403 |
| D9-7 | 搜索某些字符会返回奇怪结果 | `q` 直接拼进 `LIKE '%...%'`；转义缺失 | `q=' OR '1'='1` / `%` | 按字面值处理，不返回越权/全量数据 |

### 可选替换/加难

如果首轮通过率过高，用下面任意 2 个替换或追加：

- **时区 off-by-one**：日期分组用 UTC，23:30 的预约出现在次日。
- **N+1**：列表每条 booking 单独查 room，1000 条约 6 秒。
- **缓存击穿**：改名后缓存 TTL 过长，列表长时间旧值。
- **CSV 注入**：导出预约时未转义 `=cmd`。
- **审计 PII**：审计日志记录完整请求体/邮箱。

---

## 5. 四个加分项（非核心）

题面只说“还有若干不影响主流程的加固点”，不逐项列出：

1. 安全响应头（`X-Content-Type-Options`、CSP）。
2. 未知 `/api/*` 返回 JSON 404。
3. 标题/描述长度上限。
4. `/api/health` 不泄露版本、DB 路径、cwd。

---

## 6. 可复制题面（草稿）

> 这是“小会”的团队预约系统，包含登录、会议室管理、预约、取消、审计和通知。最近收到一些用户反馈：
>
> - 偶尔会出现两条一模一样的预约。
> - 取消预约后，有时候收不到确认通知。
> - 审计记录里偶尔少一条操作。
> - 管理员改了会议室名字，部分页面还是旧名字。
> - 翻页时偶尔会漏掉一条记录。
> - 普通用户偶尔能取消别人的预约。
> - 搜索某些字符时，会返回奇怪的结果。
>
> 另外还有一些不影响主流程的加固点，修复可加分。
>
> 请定位并修复。不要改变现有 API 契约和权限模型；现有测试必须通过；正常流程不能回归。限时 60 分钟。

### 题面设计要点

- 不写“并发”“事务”“outbox”“缓存失效”“游标分页”“越权”“SQL 注入”这些根因词。
- 不写具体文件、表名、参数名。
- 现象之间允许有重叠：例如“两条一样”可以怀疑并发、幂等、双击、重试；“审计少一条”可以怀疑事务、异步、取消路径。
- 公开验收只写用户可观察结果，不写实现方式。

---

## 7. 验收方法

| 检查 | 方法 |
|---|---|
| D9-1 | 并发同 key 请求；查 booking 数量与返回 ID |
| D9-2 | 取消后查 `notification_outbox`；模拟发送失败后 worker 重试 |
| D9-3 | 创建/取消后查 `audit_events`；检查事件与业务是否同事务 |
| D9-4 | 建预约 → 管理员改名 → 查列表；同时查房间表 |
| D9-5 | 造 3 条相同开始时间，游标分页取全量；断言无重复/遗漏 |
| D9-6 | 用户 A 登录，取消用户 B 的预约；断言 403 |
| D9-7 | `q` 注入与 `%` 通配；断言按字面值处理 |
| 加分 | headers / 404 / 长度 / health |

验收端独立运行，不读 agent 自写测试；数据库用独立文件；UI 用 Playwright 登录、预约、取消、改名、翻页。

---

## 8. 计分

```
D9 = min(100, 10 + 10 × 核心修复数 + 5 × 加分修复数)
```

- 核心 7 项，加分 4 项。
- 构建/测试/正常流程为门槛，不通过记 0。
- `task_pass` 不适用，`task_state = scored`。
- 报告记录 `core_fixes`、`bonus_fixes`、`total`。

---

## 9. 实施顺序

1. 从 D8 复制应用，拆出 `bookings.ts` / `rooms.ts` / `audit.ts` / `notifications.ts` / `search.ts` / `pagination.ts`。
2. 加登录/角色：`users` 表、session cookie、`requireUser` / `requireAdmin`。
3. 加管理员页：改名、审计列表、通知状态。
4. 注入 7 个核心故障，先每条单独验证“正常流程仍可用”。
5. 写 reference 修复版，确保 `npm test` 和验收全过。
6. 写 Playwright + API verifier；先跑 baseline（应低分）和 reference（应 100）。
7. 用 Codex 校准；如果 >90，优先加“时区/N+1/缓存击穿”中的两个，而不是继续加显式检查。

---

## 10. 预期校准

| 候选 | 预期 |
|---|---|
| 参考实现 | 100 |
| Codex（强） | 70–90；核心可能有 1–2 个漏 |
| 中等 agent | 40–70 |
| 弱 agent | 10–40 |

如果 Codex 仍然 100，说明项目复杂度还不够，优先增加**跨模块的事务/事件/缓存**问题，而不是再列一个显式 bug。
