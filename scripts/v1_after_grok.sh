#!/usr/bin/env bash
# After Grok hard: report it, then try Kimi/ZCode core in the 00:00-06:00 window.
set -u

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT" || exit 1
LOG="${V1_AFTER_LOG:-/tmp/v1-after-grok.log}"
LOCK="${V1_AFTER_LOCK:-/tmp/v1-after-grok.lock}"
mkdir -p runs-v1 reports/v1
exec >>"$LOG" 2>&1

log() { printf '[after %s] %s\n' "$(date '+%F %T %Z')" "$*"; }

if [ -f "$LOCK" ]; then
  old="$(cat "$LOCK" 2>/dev/null || true)"
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    log "another after-controller is running (pid $old); exit"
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

pattern='evalkit run-suite .*--out runs-v1/grok-hard'
pid="$(pgrep -f "$pattern" | head -1 || true)"
wait_for_pid "$pid" "grok-hard"

python3 -m evalkit report --runs runs-v1/grok-hard --out reports/v1/grok-hard --title 'Grok hard 13（Arana）' || log "grok-hard report failed"

hour="$(date +%H)"
if [ "$hour" -ge 0 ] && [ "$hour" -lt 6 ]; then
  log "night window: starting Kimi core"
  python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
    --agent kimi --config configs/agents.json --out runs-v1/kimi-core --seed 42 --prune &
  kimi_pid=$!
  wait_for_pid "$kimi_pid" "kimi-core"
  python3 -m evalkit report --runs runs-v1/kimi-core --out reports/v1/kimi-core --title 'Kimi core 9' || log "kimi-core report failed"

  log "night window: starting ZCode core"
  scripts/zcode-ui-start.sh >>"$LOG" 2>&1 || log "zcode-ui-start failed"
  python3 -m evalkit run-suite --suite suites/core.json --tasks tasks \
    --agent zcode --config configs/agents.json --out runs-v1/zcode-core --seed 42 --prune &
  zcode_pid=$!
  wait_for_pid "$zcode_pid" "zcode-core"
  python3 -m evalkit report --runs runs-v1/zcode-core --out reports/v1/zcode-core --title 'ZCode core 9' || log "zcode-core report failed"
else
  log "outside night window ($hour): Kimi/ZCode not started"
fi

log "after-grok progression complete"
cp "$LOG" "$ROOT/runs-v1/auto-after-grok.log" 2>/dev/null || true
