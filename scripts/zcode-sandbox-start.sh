#!/bin/sh
set -eu

WORKSPACE="${1:?workspace required}"
shift
PORT="${1:-9225}"
if [ "$#" -gt 0 ]; then shift; fi
# The adapter supplies additional --tmpfs mounts for private evald directories.
SANDBOX_WORKSPACE="${ZCODE_SANDBOX_WORKSPACE:-$HOME/.zcode-eval-work}"
mkdir -p "$SANDBOX_WORKSPACE" /tmp/opencode
REPO="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
for hidden in "$REPO/tasks" "$REPO/reports" "$REPO/archives" "$REPO/skills" "$REPO/var" "$REPO/.codegraph" "$REPO"/runs "$REPO"/runs-*; do
  [ -d "$hidden" ] || continue
  set -- "$@" --tmpfs "$hidden"
done
ROOT="$(mktemp -d /tmp/opencode/zcode-sandbox-XXXXXX)"
mkdir -p "$ROOT/cli" "$ROOT/profile" "$ROOT/workspace" "$ROOT/v2"
cp -a "$HOME/.zcode/v2/." "$ROOT/v2/"
rm -f "$ROOT/v2/tasks-index.sqlite" "$ROOT/v2/tasks-index.sqlite-wal" "$ROOT/v2/tasks-index.sqlite-shm"
# The copied ZCode state can reference draft workspace directories. Recreate
# their names as empty directories so the app's default cwd exists and bash
# can start; no previous file contents are copied.
if [ -d "$HOME/.zcode/workspace" ]; then
  for dir in "$HOME/.zcode/workspace"/*; do
    [ -d "$dir" ] || continue
    mkdir -p "$ROOT/workspace/$(basename "$dir")"
  done
fi

LOG="$ROOT/zcode.log"
PIDFILE="$ROOT/pid"
setsid bwrap --dev-bind / / \
  --bind "$ROOT/cli" "$HOME/.zcode/cli" \
  --bind "$ROOT/v2" "$HOME/.zcode/v2" \
  --bind "$ROOT/workspace" "$HOME/.zcode/workspace" \
  --bind "$ROOT/profile" "$HOME/.config/ZCode" \
  --tmpfs /tmp/opencode \
  "$@" \
  --bind "$WORKSPACE" "$SANDBOX_WORKSPACE" \
  -- /opt/ZCode/zcode --user-data-dir="$HOME/.config/ZCode" --remote-debugging-port="$PORT" --no-sandbox \
  >"$LOG" 2>&1 &
echo $! > "$PIDFILE"
echo "$ROOT" > /tmp/opencode/zcode-sandbox-current

i=0
while [ "$i" -lt 30 ]; do
  if curl -sf "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
    echo "$ROOT"
    exit 0
  fi
  i=$((i + 1))
  sleep 1
done

kill -TERM "-$(cat "$PIDFILE")" 2>/dev/null || true
echo "ZCode sandbox did not start; see $LOG" >&2
exit 1
