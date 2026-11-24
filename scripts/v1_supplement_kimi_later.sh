#!/bin/bash
# Run the remaining Kimi supplement after the 5-hour quota window resets.
# The supplement script skips every already-valid run, so this only fills Kimi.
set -u
cd -- "$(dirname -- "$0")/.."

TARGET=$(date -d 'today 21:05' +%s)
NOW=$(date +%s)
if [ "$NOW" -lt "$TARGET" ]; then
  SLEEP=$((TARGET - NOW))
  echo "[kimi-supplement] sleeping ${SLEEP}s until 21:05"
  sleep "$SLEEP"
fi

while pgrep -f 'v1_stability_supplement.py' >/dev/null 2>&1; do
  echo "[kimi-supplement] waiting for the current supplement run to finish"
  sleep 60
done

echo "[kimi-supplement] starting at $(date '+%F %T')"
python3 scripts/v1_stability_supplement.py
echo "[kimi-supplement] done at $(date '+%F %T')"
