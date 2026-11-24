#!/bin/sh
set -eu

if [ "$#" -lt 1 ]; then
  echo "usage: EVALKIT_ROOT=<repo> $0 <run-dir> [judge-config]" >&2
  exit 2
fi
RUN="$1"
CONFIG="${2:-configs/judge.json}"
ROOT="${EVALKIT_ROOT:-$(pwd)}"
cd "$ROOT"
python3 -m evalkit judge run --run "$RUN" --config "$CONFIG"
