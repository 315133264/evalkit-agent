#!/bin/bash
# Run ZCode hard after Kimi hard finishes, so timing-sensitive tasks do not
# overlap. Logs to /tmp/opencode/v1-zcode-hard.log.
set -u
cd -- "$(dirname -- "$0")/.."
LOG=/tmp/opencode/v1-zcode-hard.log
exec >>"$LOG" 2>&1

echo "[controller] $(date '+%F %T') waiting for Kimi hard"
for _ in $(seq 1 480); do
  if ! pgrep -f "evalkit run-suite.*runs-v1/kimi-hard" >/dev/null 2>&1; then
    break
  fi
  sleep 60
done
echo "[controller] $(date '+%F %T') Kimi hard no longer running"

if pgrep -f "evalkit run-suite.*runs-v1/zcode-hard" >/dev/null 2>&1; then
  echo "[controller] ZCode hard already running; exit"
  exit 0
fi

rm -rf runs-v1/zcode-smoke-hard
python3 -m evalkit run --task dev-smoke --agent zcode \
  --config configs/agents.json --out runs-v1/zcode-smoke-hard --prune
smoke=$?
echo "[controller] $(date '+%F %T') ZCode smoke exit=$smoke"
if [ "$smoke" -ne 0 ]; then
  echo "[controller] smoke failed; aborting ZCode hard"
  exit 1
fi

rm -rf runs-v1/zcode-hard
python3 -m evalkit run-suite --suite suites/hard.json --tasks tasks \
  --agent zcode --config configs/agents.json --out runs-v1/zcode-hard \
  --dataset hard --seed 42 --prune
echo "[controller] $(date '+%F %T') ZCode hard exit=$?"
