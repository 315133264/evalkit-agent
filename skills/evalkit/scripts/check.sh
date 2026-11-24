#!/bin/sh
set -eu

ROOT="${EVALKIT_ROOT:-$(pwd)}"
cd "$ROOT"
python3 -m unittest discover -s tests -q
python3 -m evalkit validate --tasks tasks --suites suites
python3 -m evalkit doctor --config configs/agents.json
