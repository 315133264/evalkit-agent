# 排查

## 通用

```bash
python3 -m evalkit doctor --config configs/agents.json
python3 -m evalkit config-check --config configs/agents.json
python3 -m evalkit validate --tasks tasks
python3 -m evalkit isolation-check --config configs/agents.json
```

常见：

- `bwrap: Can't mkdir /work`：bwrap 目标目录不存在或无权限；用已存在目录。
- 端口占用：ZCode 9222/9225、Grok 9223、回传 8765；先查进程。
- `npm ci` 失败：检查网络/离线缓存；`--prefer-offline`。
- 权限 root-only：Grok 中断后用 `evalkit arana-restore`。
- verification 缺文件：看 `logs/verifier-*.stderr.log`。

## Codex

- `codex --version`、`config-check`
- bwrap 只挂工作区/运行时；`codex_home` 复制 auth
- `--ephemeral` 避免历史会话
- 缓存大：`--prune` 清理 `codex-home/{cache,plugins,log,sessions}`

## ZCode

- 启动：`scripts/zcode-ui-start.sh`（人工/调试）
- 正式：`scripts/zcode-sandbox-start.sh <workspace> 9225`
- 权限弹窗：`scripts/zcode-ui-send.cjs` 必须切“完全访问”，勾选风险确认
- cwd 缺失/`/bin/bash ENOENT`：沙盒预建 `draft-*` 目录
- 额度：体验额度/GLM Coding Plan；`service_error` 停止
- 视频/媒体：先确认模型菜单是否有视频模型；没有就走代码/ffmpeg；视频资源包独立

## Kimi

- `kimi provider list`
- 登录：真实 HOME 下重新登录；token 空会 `no credential configured`
- 5 小时/7 天额度：`service_error`；不要反复 `-p` 试探
- 闭卷：干净 HOME；复制 `config.toml`、`credentials/`、`oauth/`、`server.token`、`region`、`device_id`
- MCP 插件报错可忽略，不影响主流程

## Grok

- 桌面端必须在线：`/opt/Grok Bot/grok-bot --remote-debugging-port=9223`
- Arana 回传：`~/arana-bridge/arana status`
- 正式路径：`grok-arana`，每次 send 独立 job
- 不用 GUI 做正式闭卷
- 中断后：`evalkit arana-restore --state runs/<run>/logs/closed-book.json`
- 隔离是 job 级 + root-hide，不是账号级；严格隔离需独立账号/VM

## 媒体

- `ffprobe`/`ffmpeg` 是否安装
- 视频：分辨率、时长、音轨、编码
- 图片：格式、比例、尺寸、OCR/人工
- 质量分 pending 不阻塞；没有视觉 judge 时不要假装评过

## 测试

```bash
python3 -m unittest discover -s tests -q
python3 -m evalkit validate --tasks tasks
```
