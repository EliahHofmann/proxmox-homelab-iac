#!/usr/bin/env bash
# Runs a command in a bubblewrap sandbox for worker code.
# Usage: sandbox.sh REPO [--ro PATH]... -- COMMAND [ARGS...]
# Read-only system; writable only REPO (except .git/config and .git/hooks, so the
# worker cannot plant hooks or fsmonitor commands that run outside the sandbox) and
# OpenCode's own state. SSH keys, the Claude login, T3 data, other projects and
# ~/.orchestrate are hidden. --ro PATH makes one more path visible read-only
# (for example a check script from ~/.orchestrate).
set -eu
REPO="$(cd "$1" && pwd -P)"; shift
extra=()
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
  case "$1" in
    --ro) p="$(realpath "$2")"; extra+=(--ro-bind "$p" "$p"); shift 2 ;;
    *) echo "sandbox.sh: unknown option $1" >&2; exit 2 ;;
  esac
done
[ "${1:-}" = "--" ] && shift
for d in .ssh .claude .t3 .orchestrate projekte .local/share/opencode .local/state .cache; do
  mkdir -p "$HOME/$d"
done
gitro=()
for p in "$REPO/.git/config" "$REPO/.git/hooks"; do
  [ -e "$p" ] && gitro+=(--ro-bind "$p" "$p")
done
exec bwrap --die-with-parent --unshare-pid \
  --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp \
  --tmpfs "$HOME/.ssh" --tmpfs "$HOME/.claude" --tmpfs "$HOME/.t3" \
  --tmpfs "$HOME/.orchestrate" --tmpfs "$HOME/projekte" \
  --bind "$REPO" "$REPO" "${gitro[@]}" \
  --bind "$HOME/.local/share/opencode" "$HOME/.local/share/opencode" \
  --bind "$HOME/.local/state" "$HOME/.local/state" \
  --bind "$HOME/.cache" "$HOME/.cache" \
  "${extra[@]}" \
  --chdir "$REPO" -- "$@"
