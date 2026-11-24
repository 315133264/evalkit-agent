#!/usr/bin/env bash
# Judge valid V1 runs and build scorecards. Skips invalid/service_error/timeout runs.
set -u

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT" || exit 1
LOG="${V1_JUDGE_LOG:-/tmp/v1-judge.log}"
LOCK="${V1_JUDGE_LOCK:-/tmp/v1-judge.lock}"
mkdir -p reports/v1
exec >>"$LOG" 2>&1

log() { printf '[judge %s] %s\n' "$(date '+%F %T %Z')" "$*"; }

if [ -f "$LOCK" ]; then
  old="$(cat "$LOCK" 2>/dev/null || true)"
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    log "another judge controller is running (pid $old); exit"
    exit 0
  fi
  rm -f "$LOCK"
fi
echo $$ >"$LOCK"
trap 'rm -f "$LOCK"' EXIT

valid_outcome() {
  python3 - "$1" <<'PY'
import json, sys
try:
    d=json.load(open(sys.argv[1] + "/run-record.json"))
except Exception:
    raise SystemExit(1)
raise SystemExit(0 if d.get("outcome") in ("passed", "scored", "partial") else 1)
PY
}

for root in codex-core codex-hard grok-core grok-hard zcode-core kimi-core-2.6.3; do
  [ -d "runs-v1/$root" ] || continue
  for run in runs-v1/$root/*; do
    [ -f "$run/run-record.json" ] || continue
    if ! valid_outcome "$run"; then
      log "skip invalid/timeout: $run"
      continue
    fi
    if [ -f "$run/judge-scores.json" ]; then
      log "judge exists: $run"
    else
      log "judging: $run"
      ok=0
      for attempt in 1 2; do
        if python3 -m evalkit judge run --run "$run" --config configs/judge.example.json; then
          ok=1
          break
        fi
        log "judge attempt $attempt failed: $run"
        sleep 10
      done
      [ "$ok" = "1" ] || { log "giving up judge: $run"; continue; }
    fi
    if [ -f "$run/judge-scores.json" ]; then
      python3 -m evalkit scorecard --run "$run" --out "$run" || log "scorecard failed: $run"
    fi
  done
done

log "building judge report"
python3 -m evalkit judge report --runs runs-v1 --out reports/v1/ai-review || log "judge report failed"
log "judge progression complete"
cp "$LOG" "$ROOT/runs-v1/auto-judge.log" 2>/dev/null || true
