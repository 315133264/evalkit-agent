#!/bin/sh
set -eu

# Closed-book wrapper for Kimi Code.
# The real ~/.kimi-code is mounted read-only; copy only config + credentials
# into the sandbox HOME so previous sessions/cache cannot leak into the run.
mkdir -p "$HOME/.kimi-code"
cp "$KIMI_CONFIG_SOURCE/config.toml" "$HOME/.kimi-code/config.toml"

# Prefer persisted runtime credentials (updated after each run), otherwise
# fall back to the login snapshot. This keeps rotated refresh tokens usable.
CRED_SOURCE="$KIMI_CONFIG_SOURCE"
if [ -n "${KIMI_RUNTIME_SOURCE:-}" ] && [ -s "$KIMI_RUNTIME_SOURCE/credentials/kimi-code.json" ]; then
  CRED_SOURCE="$KIMI_RUNTIME_SOURCE"
fi
if [ -d "$CRED_SOURCE/credentials" ]; then
  cp -a "$CRED_SOURCE/credentials" "$HOME/.kimi-code/credentials"
fi
if [ -d "$CRED_SOURCE/oauth" ]; then
  cp -a "$CRED_SOURCE/oauth" "$HOME/.kimi-code/oauth"
fi
for file in server.token region device_id; do
  if [ -f "$KIMI_CONFIG_SOURCE/$file" ]; then
    cp -a "$KIMI_CONFIG_SOURCE/$file" "$HOME/.kimi-code/$file"
  fi
done
if [ -d "$KIMI_CONFIG_SOURCE/bin" ]; then
  PATH="$KIMI_CONFIG_SOURCE/bin:$PATH"
  export PATH
fi

# Kimi's -m flag does not reuse the managed OAuth session reliably.
# Change the copied default_model/default_effort instead; the model key must
# already exist in config.toml.
if [ -n "${AGENT_MODEL:-}" ]; then
  sed -i "s|^default_model = .*|default_model = \"${AGENT_MODEL}\"|" "$HOME/.kimi-code/config.toml"
fi
if [ -n "${AGENT_REASONING_EFFORT:-}" ]; then
  sed -i "s|^default_effort = .*|default_effort = \"${AGENT_REASONING_EFFORT}\"|" "$HOME/.kimi-code/config.toml"
fi

status=0
"${KIMI_BIN:-kimi}" -p "$1" --output-format text || status=$?

# Persist refreshed credentials for the next task.
if [ -n "${KIMI_RUNTIME_SOURCE:-}" ]; then
  mkdir -p "$KIMI_RUNTIME_SOURCE/credentials" "$KIMI_RUNTIME_SOURCE/oauth"
  cp -a "$HOME/.kimi-code/credentials/." "$KIMI_RUNTIME_SOURCE/credentials/" 2>/dev/null || true
  cp -a "$HOME/.kimi-code/oauth/." "$KIMI_RUNTIME_SOURCE/oauth/" 2>/dev/null || true
fi
exit "$status"
