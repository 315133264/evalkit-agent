#!/usr/bin/env bash
# Night window: wait until 00:00 local, then run Kimi core and ZCode core.
set -u

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT" || exit 1
LOG="${V1_NIGHT_LOG:-/tmp/v1-night.log}"
LOCK="${V1_NIGHT_LOCK:-/tmp/v1-night.lock}"
mkdir -p runs-v1 reports/v1
exec >>"$LOG" 2>&1

log() { printf '[night %s] %s\n' "$(date '+%F %T %Z')" "$*"; }

if [ -f "$LOCK" ]; then
  old="$(cat "$LOCK" 2>/dev/null || true)"
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    log "another night controller is running (pid $old); exit"
    exit 0
  fi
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
      log "$label still running"
    fi
  done
  wait "$pid" 2>/dev/null || true
  log "$label finished"
}

# Wait for 00:00 local. If already 00-05, proceed immediately.
while :; do
  hour="$(date +%H)"
  if [ "$hour" = "00" ] || [ "$hour" = "01" ] || [ "$hour" = "02" ] || [ "$hour" = "03" ] || [ "$hour" = "04" ] || [ "$hour" = "05" ]; then
    break
  fi
  log "waiting for 00:00 (now $(date '+%H:%M'))"
  sleep 1800
done

log "night window started: Kimi core"
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent kimi --config configs/agents.json --out runs-v1/kimi-core --seed 42 --prune &
kimi_pid=$!
wait_for_pid "$kimi_pid" "kimi-core"
python3 -m evalkit report --runs runs-v1/kimi-core --out reports/v1/kimi-core --title 'Kimi core 9' || log "kimi-core report failed"

log "night window: ZCode core"
scripts/zcode-ui-start.sh >>"$LOG" 2>&1 || log "zcode-ui-start failed"
python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
  --agent zcode --config configs/agents.json --out runs-v1/zcode-core --seed 42 --prune &
zcode_pid=$!
wait_for_pid "$zcode_pid" "zcode-core"
python3 -m evalkit report --runs runs-v1/zcode-core --out reports/v1/zcode-core --title 'ZCode core 9' || log "zcode-core report failed"

log "night progression complete"
cp "$LOG" "$ROOT/runs-v1/auto-night.log" 2>/dev/null || true
