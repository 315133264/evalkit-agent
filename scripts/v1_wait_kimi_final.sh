#!/bin/bash
# Wait for the Kimi hard retry and the final report regeneration, then print
# the tail of both logs. Safe to run in the background.
while pgrep -f 'v1_kimi_hard_retry.py' >/dev/null 2>&1; do
  sleep 60
done
while pgrep -f 'v1_finalize_hard.py' >/dev/null 2>&1; do
  sleep 60
done
echo "KIMI_HARD_AND_FINALIZE_DONE"
echo "--- kimi retry tail ---"
tail -30 /tmp/opencode/v1-kimi-hard-retry.log 2>/dev/null
echo "--- finalize tail ---"
tail -30 /tmp/opencode/v1-finalize-hard.log 2>/dev/null
