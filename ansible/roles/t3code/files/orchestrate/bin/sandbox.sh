#!/usr/bin/env bash
# Runs a command in a bubblewrap sandbox for worker code.
# Usage: sandbox.sh REPO [--ro PATH]... -- COMMAND [ARGS...]
#
# Allowlist: $HOME is an empty tmpfs; only the OpenCode program and config, git's
# global config and the REPO are mounted. OpenCode state starts empty for every run,
# its cache is an overlay whose writes are thrown away. Writable is only the REPO,
# without .git/config, .git/hooks and .git/info, so the worker cannot plant hooks,
# fsmonitor commands or attributes that would run outside the sandbox.
# /run (user bus, runtime sockets) is hidden; --ro PATH shows one more path read-only
# (for example a check script from ~/.orchestrate).
set -eu
REPO="$(cd "$1" && pwd -P)"; shift
[ -d "$REPO/.git" ] && [ ! -L "$REPO/.git" ] || { echo "sandbox.sh: $REPO/.git must be a directory" >&2; exit 2; }
mkdir -p "$REPO/.git/hooks" "$REPO/.git/info"
extra=()
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
  case "$1" in
    --ro) p="$(realpath "$2")"; extra+=(--ro-bind "$p" "$p"); shift 2 ;;
    *) echo "sandbox.sh: unknown option $1" >&2; exit 2 ;;
  esac
done
[ "${1:-}" = "--" ] && shift
mkdir -p "$HOME/.cache/opencode"
ro=()
for p in "$HOME/.local/bin" "$HOME/.local/lib" "$HOME/.config/opencode" "$HOME/.gitconfig"; do
  [ -e "$p" ] && ro+=(--ro-bind "$p" "$p")
done
exec bwrap --die-with-parent --new-session --unshare-pid --unshare-ipc --unshare-uts \
  --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /run \
  --tmpfs "$HOME" "${ro[@]}" \
  --overlay-src "$HOME/.cache/opencode" --tmp-overlay "$HOME/.cache/opencode" \
  --bind "$REPO" "$REPO" \
  --ro-bind "$REPO/.git/config" "$REPO/.git/config" \
  --ro-bind "$REPO/.git/hooks" "$REPO/.git/hooks" \
  --ro-bind "$REPO/.git/info" "$REPO/.git/info" \
  "${extra[@]}" \
  --unsetenv DBUS_SESSION_BUS_ADDRESS --unsetenv XDG_RUNTIME_DIR --unsetenv SSH_AUTH_SOCK \
  --setenv HOME "$HOME" \
  --chdir "$REPO" -- "$@"
