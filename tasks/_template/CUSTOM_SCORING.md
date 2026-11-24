# 自定义评分

默认用 `rubric.json` + `weighted/count/f1/media` 即可。需要特殊公式时：

1. 在任务目录放 `scoring.py`：

```python
def score(ctx):
    checks = {c["id"]: c for c in ctx["checks"]}
    value = float(ctx["metrics"].get("score", 0))
    passed = bool(checks.get("check-1", {}).get("passed")) and value >= 70
    return {
        "task_score": value,
        "task_pass": passed,
        "state": "passed" if passed else "partial",
        "metrics": {"score": value},
        "critical_failures": [] if passed else ["check-1"],
    }
```

2. 在 `task.json` 指定：

```json
"scoring": {
  "strategy": "custom",
  "rubric_file": "rubric.json",
  "pass_rule": "none",
  "threshold": null,
  "custom_scorer": "scoring.py"
}
```

`ctx` 包含 `task`、`rubric`、`checks`、`metrics`、`media`、`items`、`manual_scores`、`meta`。

## 运行次数

在 `task.json` 增加：

```json
"repeats": 1
```

默认 1 次；`evalkit run` 和 `run-suite` 都会按这个值重复。若 suite 里显式写了 `repeats`，以 suite 为准。
