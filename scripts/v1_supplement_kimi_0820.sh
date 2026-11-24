#!/bin/bash
# Fill Kimi M1/D5/D3/X2 after the next 5-hour quota reset.
set -u
cd -- "$(dirname -- "$0")/.."

TARGET=$(date -d 'today 08:20' +%s)
NOW=$(date +%s)
if [ "$NOW" -lt "$TARGET" ]; then
  SLEEP=$((TARGET - NOW))
  echo "[kimi-supplement-3] sleeping ${SLEEP}s until 08:20"
  sleep "$SLEEP"
fi

while pgrep -f 'v1_stability_supplement.py' >/dev/null 2>&1; do
  echo "[kimi-supplement-3] waiting for another supplement run"
  sleep 60
done

echo "[kimi-supplement-3] starting at $(date '+%F %T')"
python3 scripts/v1_stability_supplement.py
echo "[kimi-supplement-3] done at $(date '+%F %T')"
