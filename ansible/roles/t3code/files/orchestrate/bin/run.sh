#!/usr/bin/env bash
# Runs one worker task with OpenCode on a home-server model.
# Usage: [ORCH_NET=1] run.sh MODEL REPO PROMPT_FILE TIMEOUT_MIN LOG  (ORCH_NET=1: full network, owner's OK)
#
# The worker never touches REPO: it works in a throwaway clone inside the sandbox.
# Afterwards only its commits are fetched into REPO and fast-forwarded; nothing from
# the clone's .git (config, hooks) is ever used outside the sandbox.
# Writes LOG and LOG.meta: rc, seconds, commits, dirty (uncommitted files left in the
# clone; the clone is kept for inspection then, path in work=).
set -u
MODEL="$1"; REPO="$2"; PROMPT="$3"; TIMEOUT_MIN="$4"; LOG="$5"
BIN="$(cd "$(dirname "$0")" && pwd -P)"
mkdir -p "$(dirname "$LOG")"
rm -f "$LOG.meta"
meta() { echo "$* model=$MODEL" > "$LOG.meta"; }
cd "$REPO" 2>/dev/null || { meta "rc=2 seconds=0 error=no-repo"; exit 2; }
REPO="$(pwd -P)"
export GIT_CONFIG_NOSYSTEM=1
G=(git --no-optional-locks -c core.fsmonitor= -c core.hooksPath=/dev/null -c core.attributesFile=/dev/null)
[ -z "$("${G[@]}" status --porcelain)" ] || { meta "rc=2 seconds=0 error=repo-not-clean"; exit 2; }
before=$("${G[@]}" rev-parse --verify --quiet HEAD) || { meta "rc=2 seconds=0 error=no-commit"; exit 2; }
branch=$("${G[@]}" symbolic-ref --short HEAD)
WORK="$(mktemp -d /tmp/orch-work.XXXXXX)"
"${G[@]}" clone --quiet --no-local --branch "$branch" "$REPO" "$WORK/repo" || { meta "rc=2 seconds=0 error=clone"; exit 2; }
git -C "$WORK/repo" config user.name "$("${G[@]}" config user.name || echo worker)"
git -C "$WORK/repo" config user.email "$("${G[@]}" config user.email || echo worker@localhost)"
start=$(date +%s)
TASK="$(cat "$PROMPT")"
net=(); [ "${ORCH_NET:-0}" = 1 ] && net=(--net)
timeout "${TIMEOUT_MIN}m" "$BIN/sandbox.sh" "$WORK/repo" --git-rw "${net[@]}" -- \
  opencode run --auto --archived --standalone \
  --model "nas/$MODEL" --title "orchestrate $(basename "$REPO") $(basename "$PROMPT")" \
  "$TASK" > "$LOG" 2>&1
rc=$?
secs=$(( $(date +%s) - start ))
# Untrusted clone: only fetch objects from it (no hooks, no checkout there)
"${G[@]}" -c protocol.file.allow=always fetch --quiet --no-tags "file://$WORK/repo" \
  "+refs/heads/$branch:refs/orchestrate/last" 2>>"$LOG"
if ! "${G[@]}" merge-base --is-ancestor "$before" refs/orchestrate/last 2>/dev/null; then
  meta "rc=$rc seconds=$secs error=history-rewritten work=$WORK"; exit 3
fi
"${G[@]}" merge --quiet --ff-only refs/orchestrate/last 2>>"$LOG"
commits=$("${G[@]}" rev-list --count "$before..HEAD")
# Python and test caches do not count as unfinished work
dirty=$("$BIN/sandbox.sh" "$WORK/repo" -- git status --porcelain 2>/dev/null \
  | grep -vE '(__pycache__|\.pytest_cache|\.mypy_cache)/?$' | wc -l)
if [ "$dirty" = 0 ]; then rm -rf "$WORK"; work=; else work=" work=$WORK"; fi
meta "rc=$rc seconds=$secs commits=$commits dirty=$dirty$work"
