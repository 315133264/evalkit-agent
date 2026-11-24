#!/bin/sh
set -eu

ROOT="${1:-$(cat /tmp/opencode/zcode-sandbox-current 2>/dev/null || true)}"
[ -n "$ROOT" ] || exit 0
if [ -f "$ROOT/pid" ]; then
  PID="$(cat "$ROOT/pid")"
  kill -TERM "-$PID" 2>/dev/null || kill -TERM "$PID" 2>/dev/null || true
  sleep 2
fi
rm -rf "$ROOT"
rm -f /tmp/opencode/zcode-sandbox-current
