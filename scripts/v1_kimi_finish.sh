#!/usr/bin/env bash
# Finish Kimi 2.6.3 core in two quota windows:
#   01:20 - M2 + I1
#   06:30 - V1
# M1 standard timeout stays as a result; no extended Kimi M1 by default.
set -u

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT" || exit 1
LOG="${V1_KIMI_FINISH_LOG:-/tmp/v1-kimi-finish.log}"
LOCK="${V1_KIMI_FINISH_LOCK:-/tmp/v1-kimi-finish.lock}"
mkdir -p runs-v1/invalid reports/v1
exec >>"$LOG" 2>&1

log() { printf '[kimi-finish %s] %s\n' "$(date '+%F %T %Z')" "$*"; }

if [ -f "$LOCK" ]; then
  old="$(cat "$LOCK" 2>/dev/null || true)"
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    log "another Kimi finish controller is running (pid $old); exit"
    exit 0
  fi
  rm -f "$LOCK"
fi
echo $$ >"$LOCK"
trap 'rm -f "$LOCK"' EXIT

wait_until() {
  local target="$1" label="$2"
  local now
  now="$(date +%s)"
  if [ "$now" -lt "$target" ]; then
    log "waiting for $label"
    while [ "$(date +%s)" -lt "$target" ]; do
      sleep 1800
      log "still waiting for $label ($(date '+%H:%M'))"
    done
  fi
}

next_epoch() {
  local spec="$1"
  local target
  target="$(date -d "$spec" +%s)"
  if [ "$target" -le "$(date +%s)" ]; then
    target="$(date -d "tomorrow ${spec#today }" +%s)"
  fi
  printf '%s' "$target"
}

judge_new() {
  local run
  for run in runs-v1/kimi-core-2.6.3/*; do
    [ -f "$run/run-record.json" ] || continue
    [ -f "$run/judge-scores.json" ] && continue
    if ! python3 - "$run" <<'PY'
import json, sys
try: d=json.load(open(sys.argv[1] + "/run-record.json"))
except Exception: raise SystemExit(1)
raise SystemExit(0 if d.get("outcome") in ("passed", "scored", "partial") else 1)
PY
    then continue; fi
    log "judging $run"
    for attempt in 1 2; do
      if python3 -m evalkit judge run --run "$run" --config configs/judge.example.json; then break; fi
      log "judge attempt $attempt failed"
      sleep 10
    done
    [ -f "$run/judge-scores.json" ] && python3 -m evalkit scorecard --run "$run" --out "$run" || true
  done
}

run_stage() {
  local label="$1" suite="$2"
  log "starting $label"
  python3 -m evalkit run-suite --suite "$suite" --tasks tasks \
    --agent kimi --config configs/agents.json \
    --out runs-v1/kimi-core-2.6.3 --seed 42 --prune &
  local pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    sleep 1800
    kill -0 "$pid" 2>/dev/null && log "$label still running"
  done
  wait "$pid" 2>/dev/null || true
  python3 -m evalkit report --runs runs-v1/kimi-core-2.6.3 --out reports/v1/kimi-core --title 'Kimi core 9（2.6.3）' || log "report failed"
  judge_new
}

# Window 1: M2 + I1 (after ~01:11 quota reset).
wait_until "$(next_epoch 'today 01:20')" "01:20 quota window"
mv runs-v1/kimi-core-2.6.3/m2-video-diagnosis-kimi-* runs-v1/invalid/ 2>/dev/null || true
mv runs-v1/kimi-core-2.6.3/i1-poster-kimi-* runs-v1/invalid/ 2>/dev/null || true
cat > /tmp/kimi-window1.json <<'EOF'
{"schema_version":"0.1","id":"kimi-window1","tasks":["m2-video-diagnosis","i1-poster"],"repeats":1}
EOF
run_stage "Kimi M2+I1" /tmp/kimi-window1.json

# Window 2: V1 (next reset ~06:20).
wait_until "$(next_epoch 'today 06:30')" "06:30 quota window"
mv runs-v1/kimi-core-2.6.3/v1-pour-kimi-* runs-v1/invalid/ 2>/dev/null || true
cat > /tmp/kimi-window2.json <<'EOF'
{"schema_version":"0.1","id":"kimi-window2","tasks":["v1-pour"],"repeats":1}
EOF
run_stage "Kimi V1" /tmp/kimi-window2.json

python3 -m evalkit judge report --runs runs-v1 --out reports/v1/ai-review || log "judge report failed"
log "Kimi finish complete"
cp "$LOG" "$ROOT/runs-v1/auto-kimi-finish.log" 2>/dev/null || true
