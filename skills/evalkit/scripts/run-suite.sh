#!/bin/sh
set -eu

if [ "$#" -lt 3 ]; then
  echo "usage: EVALKIT_ROOT=<repo> $0 <suite.json> <agent> <out-dir> [extra evalkit args...]" >&2
  exit 2
fi
SUITE="$1"
AGENT="$2"
OUT="$3"
shift 3
ROOT="${EVALKIT_ROOT:-$(pwd)}"
cd "$ROOT"
python3 -m evalkit run-suite --suite "$SUITE" --tasks tasks \
  --agent "$AGENT" --config configs/agents.json --out "$OUT" --prune "$@"
