#!/bin/sh
set -eu

# Start the ZCode desktop app with the DevTools endpoint used by
# scripts/zcode-ui-send.cjs. The app must stay running for the whole suite.
CDP_URL="${ZCODE_CDP_URL:-http://127.0.0.1:9222}"
LOG="${ZCODE_UI_LOG:-/tmp/opencode/zcode-ui.log}"
mkdir -p "$(dirname "$LOG")"

if curl -sf "$CDP_URL/json/version" >/dev/null 2>&1; then
  echo "ZCode CDP already available at $CDP_URL"
  exit 0
fi

if pgrep -f '^/opt/ZCode/zcode' >/dev/null 2>&1; then
  echo "ZCode is already running without CDP. Close it first, then rerun this script." >&2
  exit 2
fi

nohup /opt/ZCode/zcode --remote-debugging-port="${CDP_URL##*:}" --no-sandbox >"$LOG" 2>&1 &
echo $! > /tmp/opencode/zcode-ui.pid

i=0
while [ "$i" -lt 30 ]; do
  if curl -sf "$CDP_URL/json/version" >/dev/null 2>&1; then
    echo "ZCode CDP ready at $CDP_URL"
    exit 0
  fi
  i=$((i + 1))
  sleep 1
done

echo "ZCode CDP did not become ready; see $LOG" >&2
exit 1
