#!/bin/bash
# Fill the remaining Kimi supplement after the next 5-hour quota reset.
set -u
cd -- "$(dirname -- "$0")/.."

TARGET=$(date -d 'tomorrow 02:50' +%s)
NOW=$(date +%s)
if [ "$NOW" -lt "$TARGET" ]; then
  SLEEP=$((TARGET - NOW))
  echo "[kimi-supplement-2] sleeping ${SLEEP}s until 02:50"
  sleep "$SLEEP"
fi

while pgrep -f 'v1_stability_supplement.py' >/dev/null 2>&1; do
  echo "[kimi-supplement-2] waiting for another supplement run"
  sleep 60
done

echo "[kimi-supplement-2] starting at $(date '+%F %T')"
python3 scripts/v1_stability_supplement.py
echo "[kimi-supplement-2] done at $(date '+%F %T')"
