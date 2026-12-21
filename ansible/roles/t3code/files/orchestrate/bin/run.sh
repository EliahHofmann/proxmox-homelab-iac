#!/usr/bin/env bash
# Runs one worker task with OpenCode on a home-server model.
# Usage: run.sh MODEL REPO PROMPT_FILE TIMEOUT_MIN LOG
# Writes LOG (worker output) and LOG.meta (rc, seconds, commits) when done.
set -u
MODEL="$1"; REPO="$2"; PROMPT="$3"; TIMEOUT_MIN="$4"; LOG="$5"
mkdir -p "$(dirname "$LOG")"
rm -f "$LOG.meta"
cd "$REPO" || { echo "rc=2 seconds=0 error=no-repo" > "$LOG.meta"; exit 2; }
before=$(git rev-parse --verify --quiet HEAD || echo none)
start=$(date +%s)
timeout "${TIMEOUT_MIN}m" opencode run --auto --archived --standalone \
  --model "nas/$MODEL" --title "orchestrate $(basename "$REPO") $(basename "$PROMPT")" \
  "$(cat "$PROMPT")" > "$LOG" 2>&1
rc=$?
after=$(git rev-parse --verify --quiet HEAD || echo none)
if [ "$before" = "none" ]; then
  commits=$(git rev-list --count HEAD 2>/dev/null || echo 0)
else
  commits=$(git rev-list --count "$before..HEAD" 2>/dev/null || echo 0)
fi
dirty=$(git status --porcelain | wc -l)
echo "rc=$rc seconds=$(( $(date +%s) - start )) commits=$commits dirty=$dirty model=$MODEL" > "$LOG.meta"
