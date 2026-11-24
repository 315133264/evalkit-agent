#!/usr/bin/env bash
# Resume Kimi 2.6.3 core after the 5-hour usage window resets.
# Target: 19:05 local (quota reset around 17:24 + buffer).
set -u

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT" || exit 1
LOG="${V1_KIMI_LOG:-/tmp/v1-kimi-resume.log}"
LOCK="${V1_KIMI_LOCK:-/tmp/v1-kimi-resume.lock}"
mkdir -p runs-v1/invalid reports/v1
exec >>"$LOG" 2>&1

log() { printf '[kimi-resume %s] %s\n' "$(date '+%F %T %Z')" "$*"; }

if [ -f "$LOCK" ]; then
  old="$(cat "$LOCK" 2>/dev/null || true)"
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    log "another Kimi resume controller is running (pid $old); exit"
    exit 0
  fi
  rm -f "$LOCK"
fi
echo $$ >"$LOCK"
trap 'rm -f "$LOCK"' EXIT

target_epoch="$(date -d 'today 19:05' +%s 2>/dev/null || date +%s)"
now_epoch="$(date +%s)"
if [ "$now_epoch" -lt "$target_epoch" ]; then
  log "waiting until 19:05 for quota reset"
  while [ "$(date +%s)" -lt "$target_epoch" ]; do
    sleep 1800
    log "still waiting ($(date '+%H:%M'))"
  done
fi

# Remove the invalid D5 service_error run so it does not pollute the report.
mkdir -p runs-v1/invalid
mv runs-v1/kimi-core-2.6.3/d5-cancel-kimi-* runs-v1/invalid/ 2>/dev/null || true

cat > /tmp/kimi-resume.json <<'EOF'
{
  "schema_version": "0.1",
  "id": "kimi-resume",
  "tasks": ["d5-cancel", "d8-hardening", "m1-visual-diff", "m2-video-diagnosis", "i1-poster", "v1-pour"],
  "repeats": 1
}
EOF

log "starting Kimi remaining 6 tasks"
python3 -m evalkit run-suite --suite /tmp/kimi-resume.json --tasks tasks \
  --agent kimi --config configs/agents.json \
  --out runs-v1/kimi-core-2.6.3 --seed 42 --prune &
pid=$!
while kill -0 "$pid" 2>/dev/null; do
  sleep 1800
  if kill -0 "$pid" 2>/dev/null; then
    log "Kimi remaining still running"
  fi
done
wait "$pid" 2>/dev/null || true

python3 -m evalkit report --runs runs-v1/kimi-core-2.6.3 --out reports/v1/kimi-core --title 'Kimi core 9（2.6.3）' || log "Kimi report failed"

# Judge only newly completed, valid Kimi runs; skip existing and service_error.
for run in runs-v1/kimi-core-2.6.3/*; do
  [ -f "$run/run-record.json" ] || continue
  [ -f "$run/judge-scores.json" ] && continue
  if ! python3 - "$run" <<'PY'
import json, sys
try: d=json.load(open(sys.argv[1] + "/run-record.json"))
except Exception: raise SystemExit(1)
raise SystemExit(0 if d.get("outcome") in ("passed", "scored", "partial") else 1)
PY
  then
    log "skip judge (invalid/timeout): $run"
    continue
  fi
  log "judging Kimi: $run"
  ok=0
  for attempt in 1 2; do
    if python3 -m evalkit judge run --run "$run" --config configs/judge.example.json; then ok=1; break; fi
    log "judge attempt $attempt failed: $run"
    sleep 10
  done
  [ "$ok" = "1" ] || { log "giving up judge: $run"; continue; }
  python3 -m evalkit scorecard --run "$run" --out "$run" || log "scorecard failed: $run"
done
python3 -m evalkit judge report --runs runs-v1 --out reports/v1/ai-review || log "judge report failed"
log "Kimi resume complete"
cp "$LOG" "$ROOT/runs-v1/auto-kimi.log" 2>/dev/null || true
