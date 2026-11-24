---
name: evald
version: 0.1.0
description: "Use when an AI agent needs to submit, monitor, and summarize evalkit evaluations through the evald control plane. Covers MCP tools, job/run states, quota/auth blocking, compatibility checks, and user-facing result summaries."
metadata:
  requires:
    bins: ["python3"]
---

# evald：评估服务控制面

`evald` 是常驻评估服务。AI Agent 通过 MCP 工具提交任务、查询状态、读取报告；不要直接跑 `evalkit run` 或 `nohup`。

## MCP 配置示例

把下面配置加到 MCP 客户端（路径按实际仓库调整）：

```json
{
  "mcp": {
    "evald": {
      "type": "local",
      "command": [
        "python3",
        "-m",
        "evald",
        "mcp",
        "--config",
        "/absolute/path/to/evalkit/configs/service.json"
      ],
      "enabled": true
    }
  }
}
```

服务端和 worker 可以分开运行：

```bash
python3 -m evald serve --config configs/service.json
python3 -m evald worker --loop --config configs/service.json
```

## 工具

| Tool | 用途 |
|---|---|
| `eval_submit_suite` | 提交 suite × agents × seeds，立即返回 `job_id` |
| `eval_get_job` | 查 job 状态、计数、manifest |
| `eval_get_progress` | 查阶段性结果：计数、百分比、按 Agent/任务、最近结果 |
| `eval_wait_job` | 最多等待 300 秒，直到完成/失败/阻塞 |
| `eval_list_jobs` | 列 job |
| `eval_list_runs` | 列 run，可按 job/agent/task/state 过滤 |
| `eval_get_report` | 返回计数、按 Agent 汇总、run 行和 manifest |
| `eval_compatibility` | 检查两个 job 是否可比 |
| `eval_catalog` | 列出 suite/agent/task/capabilities |
| `eval_agent_states` | 查 Agent 配额/认证/冷却状态 |
| `eval_clear_agent` | 清除 Agent 配额/认证阻塞 |
| `eval_cancel_job` | 取消未完成 run |
| `eval_retry_run` | 重试 failed/blocked/canceled run |
| `eval_recover_runs` | 回收心跳超时的 running run |

## 标准流程

### 1. 提交

调用 `eval_submit_suite`：

```json
{
  "suite": "media-generation-strict",
  "agents": ["codex", "kimi"],
  "seeds": [42],
  "dataset": "generation",
  "repeats": 1,
  "note": "媒体纯生成变体"
}
```

返回：

```json
{"job": {"id": "job_...", "state": "queued", "total_runs": 8}, "created": true}
```

**立即把 `job_id` 告诉用户**，不要阻塞等待。

### 2. 轮询阶段性结果

服务**不主动推送**。Agent 必须主动轮询 `eval_get_progress`：

```json
{"job_id": "job_...", "recent_limit": 20}
```

返回：总数、queued/running/scored/failed/blocked、百分比、按 Agent/任务统计、最近完成结果。

建议间隔 1–5 分钟；不要高频轮询。  
需要等待时可以用 `eval_wait_job`（最多 300 秒），但它只是长轮询，不是推送。

### 3. 读取结果

```json
{"job_id": "job_..."}
```

调用 `eval_get_report`，按下面格式总结：

```text
Job <id>: <state>
完成：<scored>/<total>，失败 <failed>，阻塞 <blocked>，取消 <canceled>
按 Agent：
- codex: 9/9，均分 97.2
- kimi: 8/9，均分 88.6，blocked_quota 1
下一步：<等配额 / 重试 / 可比性检查 / 生成报告>
```

### 4. 阻塞处理

- `blocked_quota`：告诉用户下一个配额窗口；不要当能力失败，不要调用 `eval_clear_agent`
- `blocked_auth`：告诉用户需要重新登录；登录后再 `eval_clear_agent`
- `blocked_network` / `service_unavailable`：等待冷却，不要连续重试
- `timeout`：标准结果，不是服务错误
- `invalid_evaluator`：框架/verifier 错误，不是 Agent 能力失败

### 5. 比较前检查

调用 `eval_compatibility`：

```json
{"job_ids": ["job_a", "job_b"], "require_same_agent_configs": false}
```

只有 `comparable=true` 才能直接比较。不同 suite、dataset、task hash 或 framework version 的结果不可比。

## 规则

1. **不要直接跑 shell**：不要调用 `evalkit run`、`nohup`、`subprocess`；只走 MCP 工具。
2. **主动轮询**：用 `eval_get_progress`，间隔 1–5 分钟；服务不会主动通知。
3. **不要改标准分**：verifier 是唯一真值；judge 只作质量旁证。
4. **不要把 blocked 当失败**：配额/认证/网络是调度状态。
5. **不要跨版本比较**：先 `eval_compatibility`。
6. **阶段性结果由 Agent 主动获取**：服务不做 push；完成后由 Agent 汇总给用户。

## 资源

- `eval://catalog`
- `eval://agents/state`
- `eval://jobs/{id}`
- `eval://jobs/{id}/runs`
- `eval://jobs/{id}/manifest`
- `eval://jobs/{id}/progress`

服务不提供推送订阅；阶段性结果统一通过 `eval_get_progress` 或 resource read 轮询。

## 故障排查

- 工具返回 `error: unknown suite`：先 `eval_catalog` 看可用 suite。
- `error: unknown agents`：先 `eval_catalog` 看可用 agent。
- `job` 一直 `queued`：检查 worker 是否在跑，Agent 是否被 `blocked_quota/auth`。
- `run` 卡在 `running`：`eval_recover_runs` 回收心跳超时任务。
- `comparable=false`：读 `reasons`，不要强行比较。

## 不要做

- 不要用 Agent 名称写业务分支；能力/资源/错误都走配置和标准状态。
- 不要伪造 run-record、judge 分或 manifest。
- 不要把一次 100 分当成稳定能力结论。
