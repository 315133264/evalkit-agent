#!/bin/sh
set -eu

workspace="$1"
set -- exec --ignore-user-config --ephemeral --skip-git-repo-check \
  --dangerously-bypass-approvals-and-sandbox --json -C "$workspace"

if [ -n "${AGENT_MODEL:-}" ]; then
  set -- "$@" -m "$AGENT_MODEL"
fi
if [ -n "${AGENT_REASONING_EFFORT:-}" ]; then
  set -- "$@" -c "model_reasoning_effort=${AGENT_REASONING_EFFORT}"
fi

exec codex "$@" -
