#!/bin/bash
# Judge+scorecard new hard runs. Kimi first (as soon as its suite ends), then
# ZCode after its suite finishes. Logs to /tmp/opencode/v1-judge-hard.log.
set -u
cd -- "$(dirname -- "$0")/.."
LOG=/tmp/opencode/v1-judge-hard.log
exec >>"$LOG" 2>&1

judge_root() {
  local root="$1"
  for run in "runs-v1/$root"/*; do
    [ -d "$run" ] || continue
    [ -f "$run/run-record.json" ] || continue
    if [ -f "$run/judge-scores.json" ] && [ -f "$run/scorecard.json" ]; then
      continue
    fi
    echo "[judge] $(date '+%F %T') $run"
    python3 -m evalkit judge run --run "$run" --config configs/judge.example.json \
      || echo "[judge] FAILED $run"
    python3 -m evalkit scorecard --run "$run" --out "$run" \
      || echo "[scorecard] FAILED $run"
  done
}

echo "[judge] $(date '+%F %T') waiting for Kimi hard"
while pgrep -f "evalkit run-suite.*runs-v1/kimi-hard" >/dev/null 2>&1; do
  sleep 60
done
echo "[judge] $(date '+%F %T') Kimi hard done; judging"
judge_root kimi-hard

echo "[judge] $(date '+%F %T') waiting for ZCode hard to start and finish"
started=0
for _ in $(seq 1 120); do
  if [ -d runs-v1/zcode-hard ]; then
    started=1
    break
  fi
  sleep 60
done
if [ "$started" -ne 1 ]; then
  echo "[judge] ZCode hard did not start within 2h; aborting"
  exit 1
fi
while pgrep -f "evalkit run-suite.*runs-v1/zcode-hard" >/dev/null 2>&1; do
  sleep 60
done
echo "[judge] $(date '+%F %T') ZCode hard done; judging"
judge_root zcode-hard
echo "[judge] $(date '+%F %T') all done"
