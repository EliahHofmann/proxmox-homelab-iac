#!/usr/bin/env bash
# Runs one worker task with OpenCode on a home-server model.
# Usage: run.sh MODEL REPO PROMPT_FILE TIMEOUT_MIN LOG
# Writes LOG (worker output) and LOG.meta (rc, seconds, commits) when done.
set -u
MODEL="$1"; REPO="$2"; PROMPT="$3"; TIMEOUT_MIN="$4"; LOG="$5"
mkdir -p "$(dirname "$LOG")"
rm -f "$LOG.meta"
cd "$REPO" || { echo "rc=2 seconds=0 error=no-repo" > "$LOG.meta"; exit 2; }
REPO="$(pwd -P)"
export GIT_CONFIG_NOSYSTEM=1
G="git --no-optional-locks -c core.fsmonitor= -c core.hooksPath=/dev/null -c core.attributesFile=/dev/null"
before=$($G rev-parse --verify --quiet HEAD || echo none)
start=$(date +%s)
TASK="$(cat "$PROMPT")"
# The worker auto-approves its own tool calls, so it runs in the sandbox (sandbox.sh)
timeout "${TIMEOUT_MIN}m" "$(dirname "$0")/sandbox.sh" "$REPO" -- \
  opencode run --auto --archived --standalone \
  --model "nas/$MODEL" --title "orchestrate $(basename "$REPO") $(basename "$PROMPT")" \
  "$TASK" > "$LOG" 2>&1
rc=$?
# .git must still be the same real directory, otherwise do not touch it
if [ ! -d .git ] || [ -L .git ]; then
  echo "rc=$rc seconds=$(( $(date +%s) - start )) error=git-dir-replaced model=$MODEL" > "$LOG.meta"; exit 3
fi
after=$($G rev-parse --verify --quiet HEAD || echo none)
if [ "$before" = "none" ]; then
  commits=$($G rev-list --count HEAD 2>/dev/null || echo 0)
else
  commits=$($G rev-list --count "$before..HEAD" 2>/dev/null || echo 0)
fi
dirty=$($G status --porcelain | wc -l)
echo "rc=$rc seconds=$(( $(date +%s) - start )) commits=$commits dirty=$dirty model=$MODEL" > "$LOG.meta"
