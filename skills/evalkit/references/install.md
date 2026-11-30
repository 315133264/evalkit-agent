# 安装与开源使用

## 依赖

必需：

- Python 3.11+
- Node.js 20+ / npm（Node/TS 任务与 Playwright 任务）
- `ffmpeg` / `ffprobe`（媒体题）
- `bwrap`（Codex/Kimi/ZCode 闭卷）

可选：

- Playwright/Chromium（D1/D3/M1）
- `cloudflared`（Grok Arana 回传）
- Docker/Podman（更严格的 GUI-agent 隔离）

检查：

```bash
python3 -m evalkit doctor --config configs/agents.json
```

## 安装框架

```bash
# 进入包含 pyproject.toml 的源码根目录
python3 -m pip install -e .
evalkit --version
```

也可以用模块方式：

```bash
python3 -m evalkit --help
```

## 配置

```bash
cp configs/judge.example.json configs/judge.json
```

- `agents.example.json` 提供无需模型账号的 `dryrun` 配置。
- `agents.json` 包含可按本机设置调整的候选 agent 命令、模型、effort 和隔离配置。
- `judge.json`：judge 命令、prompt_mode、模型、超时。

不要把 token/API key 写进仓库或报告。

## Playwright

部分题需要 `playwright-core` 和 Chromium：

```bash
npm ci --prefix vendor
# 系统 Chromium 路径可以通过 CHROME_PATH 指定
```

## Skill 安装

本仓库自带：

```text
skills/evalkit/SKILL.md
```

可链接到 agent 的 skill 目录：

```bash
ln -s "$PWD/skills/evalkit" ~/.agents/skills/evalkit
```

或复制到你的 agent 配置的 skills 目录。

## 开源前检查

- [x] 已采用 [MIT 许可证](../../../LICENSE)
- [ ] 移除私有路径/token/账号信息
- [ ] 检查 `configs/agents.json` 是否包含本机私有命令
- [ ] 检查任务 fixtures 是否有版权/隐私数据
- [ ] 确认 `archives/` 不进入发布包
- [ ] 添加 CI：`python3 -m unittest`、`evalkit validate --tasks tasks --suites suites`、`doctor`
- [ ] 文档中的绝对路径改成可配置项
