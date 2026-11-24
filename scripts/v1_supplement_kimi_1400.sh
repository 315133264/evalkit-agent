#!/bin/bash
# Final Kimi supplement item: X2 seed 43.
set -u
cd -- "$(dirname -- "$0")/.."

TARGET=$(date -d 'today 14:00' +%s)
NOW=$(date +%s)
if [ "$NOW" -lt "$TARGET" ]; then
  SLEEP=$((TARGET - NOW))
  echo "[kimi-supplement-x2] sleeping ${SLEEP}s until 14:00"
  sleep "$SLEEP"
fi

while pgrep -f 'v1_stability_supplement.py' >/dev/null 2>&1; do
  echo "[kimi-supplement-x2] waiting for another supplement run"
  sleep 60
done

echo "[kimi-supplement-x2] starting at $(date '+%F %T')"
python3 scripts/v1_stability_supplement.py
echo "[kimi-supplement-x2] done at $(date '+%F %T')"
