#!/usr/bin/env bash
# V1 autonomous progression.
# - waits for the current Grok core run-suite to finish
# - applies X2/X4 verifier fixes, re-verifies Codex X2/X4, regenerates reports
# - runs Grok hard
# - in the 00:00-06:00 window, tries Kimi core then ZCode core
# Progress is logged every 30 minutes while a stage is running.
set -u

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT" || exit 1
mkdir -p runs-v1 reports/v1
LOG="${V1_AUTO_LOG:-/tmp/v1-auto.log}"
LOCK="${V1_AUTO_LOCK:-/tmp/v1-auto.lock}"

exec >>"$LOG" 2>&1

log() {
  printf '[auto %s] %s\n' "$(date '+%F %T %Z')" "$*"
}

if [ -f "$LOCK" ]; then
  old_pid="$(cat "$LOCK" 2>/dev/null || true)"
  if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
    log "another controller is running (pid $old_pid); exit"
    exit 0
  fi
  log "removing stale lock ($old_pid)"
  rm -f "$LOCK"
fi
echo $$ >"$LOCK"
trap 'rm -f "$LOCK"' EXIT

wait_for_pid() {
  local pid="$1" label="$2"
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    log "$label already stopped"
    return 0
  fi
  log "$label running (pid $pid)"
  while kill -0 "$pid" 2>/dev/null; do
    sleep 1800
    if kill -0 "$pid" 2>/dev/null; then
      log "$label still running (pid $pid)"
    fi
  done
  wait "$pid" 2>/dev/null || true
  log "$label finished"
}

wait_for_pattern() {
  local pattern="$1" label="$2"
  local pid
  pid="$(pgrep -f "$pattern" | head -1 || true)"
  wait_for_pid "$pid" "$label"
}

run_suite() {
  local name="$1" suite="$2" agent="$3"
  shift 3
  log "starting $name: suite=$suite agent=$agent extra=$*"
  python3 -m evalkit run-suite --suite "$suite" --tasks tasks \
    --agent "$agent" --config configs/agents.json \
    --out "runs-v1/$name" --seed 42 --prune "$@" &
  local pid=$!
  wait_for_pid "$pid" "$name"
  log "finished $name with status $?"
}

report_runs() {
  local runs="$1" out="$2" title="$3"
  log "reporting $runs -> $out"
  python3 -m evalkit report --runs "$runs" --out "$out" --title "$title" || log "report failed: $out"
}

rescore_codex_hard() {
  local task run
  for task in x2-open-opt x4-arch-opt; do
    run="$(find runs-v1/codex-hard -maxdepth 1 -type d -name "${task}-codex-*" | head -1 || true)"
    if [ -n "$run" ]; then
      log "re-verifying $run"
      python3 -m evalkit verify --run "$run" || log "re-verify failed: $run"
    else
      log "run not found for $task"
    fi
  done
}

# 1) Wait for the current Grok core suite (started manually).
wait_for_pattern 'evalkit run-suite .*--out runs-v1/grok-core' 'grok-core'

# 2) Root-hide should now be restored. Fix parser, re-score Codex X2/X4.
log "applying X2/X4 parser fixes"
python3 scripts/fix_x2x4_parser.py || log "parser fix failed"
rescore_codex_hard
report_runs runs-v1/codex-core reports/v1/codex-core 'Codex core 9（gpt-6.2-astra / ultra）'
report_runs runs-v1/codex-hard reports/v1/codex-hard 'Codex hard 13（gpt-6.2-astra / ultra）'
report_runs runs-v1/grok-core reports/v1/grok-core 'Grok core 9（Arana）'

# 3) Grok hard.
run_suite grok-hard suites/hard.json grok-arana --dataset hard
report_runs runs-v1/grok-hard reports/v1/grok-hard 'Grok hard 13（Arana）'

# 4) Night window: Kimi then ZCode core. Do not run if outside 00:00-06:00.
hour="$(date +%H)"
if [ "$hour" -ge 0 ] && [ "$hour" -lt 6 ]; then
  log "night window: starting Kimi core"
  run_suite kimi-core suites/core.json kimi
  report_runs runs-v1/kimi-core reports/v1/kimi-core 'Kimi core 9'

  log "night window: starting ZCode core"
  scripts/zcode-ui-start.sh >>"$LOG" 2>&1 || log "zcode-ui-start failed"
  run_suite zcode-core suites/core.json zcode
  report_runs runs-v1/zcode-core reports/v1/zcode-core 'ZCode core 9'
else
  log "outside night window ($hour): Kimi/ZCode not started"
fi

log "V1 auto progression complete"
cp "$LOG" "$ROOT/runs-v1/auto.log" 2>/dev/null || true
