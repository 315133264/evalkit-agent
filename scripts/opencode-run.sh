#!/bin/sh
set -eu

prompt="$(cat)"
exec "${OPENCODE_BIN:-opencode}" run \
  --model "${AGENT_MODEL:-deepseek/deepseek-flash}" \
  --auto --archived --format default \
  "$prompt"
