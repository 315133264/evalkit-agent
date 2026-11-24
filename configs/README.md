# Agent 配置准备清单

目标：四家候选（Codex、Zcode、Kimi Code、Grok Bot）都跑核心 9 题；配置由你补充，成本暂不记录。

## 1. 每家必须确认的事

| 项目 | 说明 |
|---|---|
| 产品入口 | CLI / 桌面 / Web / 云电脑；写入 `entrypoint_type` |
| 非交互命令 | 能接收题面、在 workspace 内自主执行、退出码可判断 |
| Prompt 方式 | `stdin` / `arg` / `file` / `none`，与命令匹配 |
| 实际模型 | 主模型、推理档、自动路由；不可见填“未知” |
| 登录与额度 | 开跑前完成；避免把登录时间算进任务时间 |
| 权限 | 能写 workspace、运行构建/测试；不会每步弹人工批准 |
| 文件传递 | Arana/webhook 只发题面；确认远程能访问共享仓库/云电脑目录，或改用打包/人工方案 |
| 图片输入 | M1/M2 需要看图；CLI 不支持时用 `manual` 或浏览器流程 |
| 视频输入 | M2 需要看视频/关键帧；不支持时用 `manual` |
| 媒体生成 | I1/I2/V1/V2 的图像/视频服务、模型、额度；没有就记 `unsupported_configuration` |
| 隔离 | CLI 用 bwrap/容器；Web 云电脑用独立目录 + 重置 |
| 版本命令 | `version_command`，用于配置冻结和漂移检查 |

## 2. 配置模板

候选配置中的 `{project_dir}` 默认为源码项目根目录，可由 `EVALKIT_ROOT` 指定；`{user_home}` 表示当前用户目录。按本机工具安装位置调整各候选的命令和只读挂载路径。Codex 登录文件在沙箱内以只读方式挂载到临时目录。服务端按需从示例创建 `configs/judge.json` 后启用 Judge。

```json
{
  "agents": {
    "codex": {
      "name": "Codex",
      "command": ["{project_dir}/scripts/codex-run.sh", "{workspace}"],
      "prompt_mode": "stdin",
      "model": "gpt-6.2-astra",
      "reasoning_effort": "ultra",
      "version_command": ["codex", "--version"],
      "image_flag": "--image",
      "timeout_grace_seconds": 60,
      "isolation": {
        "mode": "bwrap",
        "read_paths": ["{user_home}/.npm-global", "{project_dir}/scripts"],
        "write_paths": [],
        "codex_home": true,
        "codex_auth": "{user_home}/.codex/auth.json"
      }
    },
    "zcode": {
      "name": "ZCode (desktop UI, closed-book)",
      "builtin": "zcode-ui",
      "zcode": {
        "cdp_url": "http://127.0.0.1:9222",
        "script": "{project_dir}/scripts/zcode-ui-send.cjs",
        "node_path": "{project_dir}/vendor/node_modules",
        "sandbox": {
          "enabled": true,
          "start_script": "{project_dir}/scripts/zcode-sandbox-start.sh",
          "stop_script": "{project_dir}/scripts/zcode-sandbox-stop.sh",
          "port": 9225,
          "workspace_path": "{user_home}/.zcode-eval-work"
        },
        "closed_book": {
          "enabled": true,
          "paths": [
            "{project_dir}/tasks",
            "{project_dir}/reports",
            "{project_dir}/.codegraph",
            "/tmp/evalkit",
            "{project_dir}/runs-formal",
            "{project_dir}/runs-codex-formal"
          ],
          "hide_run_siblings": "{project_dir}/runs"
        }
      },
      "timeout_grace_seconds": 120,
      "model": "GLM-5.3-Flash",
      "reasoning_effort": "max",
      "version_command": ["node", "/opt/ZCode/resources/glm/zcode.cjs", "version"],
      "notes": "桌面 UI 通过 CDP 自动化；正式评测用 scripts/zcode-sandbox-start.sh 每任务启动 bwrap 沙盒，保留原 keyring，只替换会话/profile 并隐藏题库/旧 run。"
    },
    "kimi": {
      "name": "Kimi Code (local, closed-book)",
      "command": ["{project_dir}/scripts/kimi-closed.sh", "{prompt}"],
      "prompt_mode": "arg",
      "model": "kimi-code/k3.1-pro",
      "reasoning_effort": "max",
      "version_command": ["{user_home}/.kimi-code/bin/kimi", "--version"],
      "timeout_grace_seconds": 60,
      "isolation": {
        "mode": "bwrap",
        "read_paths": ["{user_home}/.kimi-code", "{project_dir}/scripts"],
        "write_paths": [],
        "env": {"HOME": "/home/agent", "KIMI_CONFIG_SOURCE": "{user_home}/.kimi-code"}
      },
      "notes": "kimi -p 非交互；bwrap 只挂工作区和只读 Kimi 安装，包装脚本复制 config/credentials 到干净 HOME，避免历史会话进入本次运行。"
    },
    "grok-arana": {
      "name": "Grok Bot (Arana bridge)",
      "builtin": "arana",
      "arana": {
        "command": ["arana"],
        "workspace_access": "local",
        "tunnel": "auto",
        "closed_book": {
          "enabled": true,
          "paths": [
            "{project_dir}/tasks",
            "{project_dir}/reports",
            "{project_dir}/.codegraph",
            "{project_dir}/runs-formal",
            "{project_dir}/runs-codex-formal",
            "/tmp/evalkit"
          ],
          "hide_run_siblings": "{project_dir}/runs"
        }
      },
      "timeout_grace_seconds": 120,
      "notes": "正式评测首选。每次 send 是独立 webhook job；执行期间临时隐藏题库/参考答案/旧 run，结束后恢复。不要用桌面 GUI 跑正式题。"
    },
    "grok-webhook": {
      "name": "Grok Bot (webhook)",
      "builtin": "webhook",
      "webhook": {
        "url_env": "WEBHOOK_URL",
        "key_env": "WEBHOOK_KEY",
        "message_field": "message",
        "timeout_seconds": 600
      },
      "notes": "POST {message: prompt}; reply/files 写回 workspace。"
    },
    "grok-manual": {
      "name": "Grok Bot (manual)",
      "builtin": "manual",
      "timeout_grace_seconds": 0,
      "notes": "Web/云电脑人工执行；交付物放入 run workspace，再 evalkit verify --run。"
    }
  }
}
```

## 3. 先跑三个冒烟

```bash
# 配置可读、版本可见
python3 -m evalkit config-check --config configs/agents.json

# 每家跑一个 dev-smoke
python3 -m evalkit run --task dev-smoke --agent <id> \
  --config configs/agents.json --out runs/smoke --prune
```

Grok 正式评测统一走 Arana 本地桥接（需要 `cloudflared`；已安装到 `~/.local/bin/cloudflared`），桌面 GUI 只用于人工调试：

```bash
# 最小连通性测试
python3 -m evalkit arana-check --config configs/agents.json \
  --agent grok-arana --message "请只回复 OK" --timeout 150

# 端到端冒烟：Grok 直接写入工作区，自动验收
python3 -m evalkit run --task dev-smoke --agent grok-arana \
  --config configs/agents.json --out runs/smoke --prune
```

每次 `send` 都是一个独立 webhook job，题目以单条消息下发。已做污染探针：紧接 `dev-smoke` 后再发一个 job，询问上一题要求创建什么文件、内容是什么，Grok 回答“不知道”，说明 job 之间没有共享上一题的对话上下文。

本地方案依赖 Grok Bot 桌面端在线，桌面端离线会返回“本机当前未连接”。GUI 的聊天历史在账号服务端，本地 bwrap 清 profile 后仍会重新拉取，因此不要用 GUI 跑正式题。

Grok Bot 在本机运行，适配器会给题面追加工作区绝对路径，Grok 直接读文件、改代码、跑构建/测试、生成图片/视频。执行期间适配器临时把 `tasks/`、`reports/`、`.codegraph/`、汇总副本、`/tmp/evalkit` 和旧 `runs/` 设为 root-only，结束后恢复：

```bash
# 如果进程被强杀，手动恢复
python3 -m evalkit arana-restore --state runs/<run_id>/logs/closed-book.json
```

远程/云电脑模式仍可用 `workspace_access: "remote"`，此时适配器追加 JSON 交付协议：

```json
{"reply": "文字答案", "files": [{"path": "相对路径", "content": "文本内容"}]}
```

Grok 的 manual 流程作为兜底：

```bash
python3 -m evalkit run --task dev-smoke --agent grok-manual \
  --config configs/agents.json --out runs/smoke
# 在 Grok Bot 中执行 prompt，把 hello.txt 放回 runs/<run_id>/workspace/
python3 -m evalkit verify --run runs/<run_id>
```

## 4. 建议的试点

先跑 **D2 编辑冲突**，它短、能暴露命令、权限、日志和验收问题。每家一次，确认后再跑核心 9 题。

## 5. 注意

- 跑正式题用 `runs/`（工作区磁盘），不要用 `/tmp`；`--prune` 删除 `node_modules`/`dist`，并清理 Codex 的 `codex-home` 缓存。
- **Grok 的闭卷边界**：正式评测走 Arana webhook job，每次独立下发，探针未发现跨 job 上下文；执行期间适配器临时隐藏题库、参考答案、旧 run 和临时产物，正常结束自动恢复，强杀后用 `evalkit arana-restore`。但 Grok 仍与评测同一 OS 用户/账号，严格闭卷建议独立 Grok 账号 + 独立用户/容器/VM。
- Grok 已实测可直接读写本机工作区、看图、抽视频帧、生成图片和视频；不要再按“只发题面”的旧假设记 `unsupported_configuration`。
- M1/M2 如果没有图片/视频输入能力，用 `manual` 在 Web 端上传，或如实记 `unsupported_configuration`，不要静默跳过。
- I1/I2/V1/V2 如果产品没有生成能力，记 `unsupported_configuration`；媒体底线会显示“该模态缺失”，不当作能力失败。
- 暂不记录成本，报告里费用列会显示未知；不影响档次判断。

## 6. 历史实测状态（2026-11-13，仅历史）

> 以下为早期配置结果，已被后续重跑取代；当前有效结果见 `reports/STATUS.md`。

| 候选 | 入口 | 状态 |
|---|---|---|
| Codex | `codex exec` + bwrap | 15 题全部跑完；T5 确认 |
| Grok Bot | Arana 本地桥 + root-only 隐藏 | 15 题全部跑完；T1 因 D3 未过，T2–T5 暂定 |
| Kimi Code | `kimi -p` + bwrap + 干净 HOME | 核心 9 题跑完；进阶题遇 429/登录过期，结果无效 |
| ZCode | 桌面 UI + CDP + root-only 隐藏 | D1/D2/D5/D8 有效；其余被体验额度挡住 |

Kimi 启动：

```bash
python3 -m evalkit run --task dev-smoke --agent kimi \
  --config configs/agents.json --out runs/smoke-kimi --prune
```

ZCode 启动与冒烟：

```bash
scripts/zcode-ui-start.sh

python3 -m evalkit run --task dev-smoke --agent zcode \
  --config configs/agents.json --out runs/smoke-zcode --prune
```

配额限制：

- Kimi 是 5 小时滚动额度；超出后 stderr 出现 `provider.rate_limit: 429`，适配器记 `service_error`。等窗口重置后重跑 D4/D6/D9/D10。
- ZCode 是体验套餐额度；`GLM-5.3` 和 `GLM-5.3-Flash` 都可能耗尽。桌面端提示 `体验套餐可用额度已用完`，适配器记 `service_error`。需要切换 Coding Plan 或恢复额度后重跑 D3/M1/M2/I1/V1。
- ZCode 有效结果里 D1/D2 用 `GLM-5.3`，D5/D8 用 `GLM-5.3-Flash`；严格同模型基线需要额度恢复后统一重跑。

旧结果已归档到 `archives/`；新一轮四家跑完后用 `evalkit report` 生成新的 `reports/`。当前只看 `reports/STATUS.md` 和 `TASKS_ROADMAP.md`。

## 7. OpenCode 试点（2026-11-16）

OpenCode CLI 作为候选 agent，默认 `deepseek/deepseek-flash`，root-hide 隐藏评测产物：

```bash
scripts/opencode-run.sh   # 从 stdin 读 prompt，调用 opencode run --model deepseek/deepseek-flash --auto --archived
python3 -m evalkit run --task x1-bug-scope --agent opencode   --config configs/agents.json --out runs/opencode-x1 --prune
```

试点结果：

| 任务 | 自动分 | AI judge |
|---|---:|---:|
| dev-smoke | 100 | — |
| x1-bug-scope | 100 | 84 |
| web1-feed | 100 | 76 |
| fin1-recon | 100 | 72 |
| x5-cache-opt | 100 | 76 |
| sec1-audit | 100 | 72 |

结论：

- OpenCode + DeepSeek Flash 能跑通框架，且题目都能完成。
- 自动分普遍 100，说明题目对强 agent 偏显式；AI judge 能发现实现细节、边界和过度声明问题。
- root-hide 只隐藏评测产物，不隔离 OpenCode 自己的会话历史/服务；严格闭卷需要独立用户/容器/VM。
- 当前 OpenCode 结果只作流程试点，不进入四家正式选型。

## 7. 模型、重跑与媒体语义

### 模型与思考深度

```json
{
  "model": "gpt-6.2-astra",
  "reasoning_effort": "ultra"
}
```

- `model` 不填：不传模型参数，使用产品默认模型（通常是当前可用的最强默认）。
- `reasoning_effort`：Codex 用 `-c model_reasoning_effort=...`；Kimi 改 config 副本的 `default_effort`；ZCode 用 UI 思考强度滑杆；Grok 不支持显式设置时，把 `reasoning_hint` 追加到题面。
- 模型/effort 会写入 run-record；无法确认的模型要标 `model_unverified`。
- 任务级覆盖优先于 agent 配置：

```json
"models": { "zcode": "GLM-5.3" },
"reasoning_effort": { "zcode": "max" }
```

编码题用 `GLM-5.3`，图像/视频/视觉题用 `GLM-5.3-Flash`；`model_controllable=false` 的 Grok/manual/webhook 会忽略覆盖，并记录 `model_override.ignored_reason`。

### 重跑

`task.json` 增加：

```json
"repeats": 1
```

默认 1 次；`evalkit run` 和 `run-suite` 都会按这个值执行。suite 显式写 `repeats` 时以 suite 为准。

### 配额/认证

`run-suite` 默认遇到第一个 `service_error` 立即停止，并打印剩余任务。配额恢复后重新跑同一 suite 即可：

```bash
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent kimi --config configs/agents.json --out runs/kimi-core --prune
```

如果确实要跳过错误继续跑：

```bash
python3 -m evalkit run-suite ... --continue-on-service-error
```

### 媒体

- 硬性规格通过 => 任务通过，`task_score=100`。
- 质量分单独记在 `media.quality_score`，未评审时 `quality_pending=true`，作为人工评注，不阻塞通过。
- 媒体题应允许 agent 尝试不同实现/格式；最终质量仍建议人工盲评。

### 归档与隔离检查

```bash
python3 -m evalkit isolation-check --config configs/agents.json
python3 -m evalkit archive runs/old-run --out archives
```

归档目录 `archives/` 会加入 closed-book 隐藏路径；GUI 应用自身历史仍建议独立用户/容器/VM。

### 环境检查

```bash
python3 -m evalkit doctor --config configs/agents.json
```

检查 bwrap、node/npm、ffmpeg/ffprobe、Chrome、cloudflared、playwright-core、任务包和 agent 配置。
