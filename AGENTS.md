# AI Agent 使用指南

这份指南面向受托组织评测的 Agent。使用 `evald` 选择套件、提交作业、跟踪进度并汇报结果。如果你的角色是被测候选，只使用分配给你的题面、输入和工作区。题库中的参考解、验收脚本和其他运行记录由评测方保管。Judge 根据匿名评审包给出质量意见，自动验收分与 Judge 分分别记录。

## 从一次本地作业开始

在仓库根目录操作。环境需要 Python 3.11+ 和 FFmpeg 的 `ffprobe`。首次安装执行 `python3 -m pip install -e .`。依赖就绪后，下面的命令可以离线运行。`dryrun` 复制题包自带的参考产物，用于检查开发、图像和视频三类任务的评测链路。

```bash
cfg=configs/service.json
python3 -m evald init-db --config "$cfg"
job_id=$(
  python3 -m evald submit --config "$cfg" --suite smoke --agents dryrun \
    --seeds 42 --repeats 1 --idempotency-key smoke-dryrun-42-v1 |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["job"]["id"])'
)
python3 -m evald worker --config "$cfg" --drain
python3 -m evald progress --config "$cfg" --job "$job_id"
python3 -m evald report --config "$cfg" --jobs "$job_id" --out "reports/$job_id"
```

新克隆的工作区使用本地 SQLite 队列，`--drain` 会处理该队列中所有可领取的运行。共享队列应使用已有 Worker。重试同一提交时复用幂等键。独立复测或更改套件、候选、种子、数据集、重复次数时使用新键。

## 使用 MCP 调度

将 `evald mcp --config /absolute/path/to/evalkit-agent/configs/service.json` 注册为客户端的 stdio 命令，配置参数使用本机绝对路径。MCP 和 Worker 使用同一份服务配置。先调用 `eval_catalog` 查看套件和候选，再调用 `eval_submit_suite`，例如传入以下参数。

```json
{"suite":"smoke","agents":["dryrun"],"seeds":[42],"repeats":1,"idempotency_key":"smoke-dryrun-42-v1"}
```

保存返回的 `job.id`。用 `eval_get_progress` 查询进度，或用 `eval_wait_job` 等待。遇到 `blocked` 时，通过 `eval_list_runs` 和 `eval_agent_states` 查明认证或配额问题。完成后，`eval_get_report` 返回简报。上面的 `evald report` 命令可导出完整报告。[MCP 工具和参数](skills/evald/SKILL.md)

## 使用真实候选与 Judge

提交前确认候选配置 ID、模型、推理强度、隔离方式和测试预算。候选配置见 `configs/agents.json`。作业在提交时冻结题包及候选配置。认证使用本机 CLI 登录或适配器约定的环境变量，凭据保留在运行环境中。使用云端候选或云端 Judge 会向对应服务发送题面或评审包。

如需 Judge，提交前按 `configs/judge.generic.example.json` 或 `configs/judge.example.json` 配置本机的 `configs/judge.json`。Worker 从该文件选择评审命令。使用同族模型评审时，在结果里注明。[候选配置说明](configs/README.md) · [Judge 指南](JUDGE.md)

## 交付结果

向用户提供作业 ID、套件、候选、计划运行数、实际样本数，以及报告位置。`summary.md` 展示完成情况与评测结果，`tiers.md` 展示 T1–T5 所需证据。两者都有同名 JSON。零分计入统计，待人工评分且尚无数值的运行只计入完成情况。`smoke` 覆盖流程，正式能力分级需要运行对应题目。[报告规则](EVALD.md)
