#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
PORT="${1:-8770}"
echo "打开 http://127.0.0.1:${PORT}"
exec python3 scripts/calibration_server.py --port "$PORT"
