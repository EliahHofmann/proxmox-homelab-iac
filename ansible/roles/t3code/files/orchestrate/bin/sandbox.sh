#!/usr/bin/env bash
# Runs a command in a bubblewrap sandbox for worker code.
# Usage: sandbox.sh DIR [--ro PATH]... [--git-rw] [--net] -- COMMAND [ARGS...]
#
# Allowlist: $HOME is an empty tmpfs; only the OpenCode program and config and git's
# global config are mounted read-only. DIR is writable, its .git read-only unless
# --git-rw (only for the worker's own throwaway clone). OpenCode state starts empty,
# its cache is an overlay whose writes are thrown away. /run is hidden.
# Network: none, except the home-server model API, which is reachable inside as
# 127.0.0.1:8081 through a unix-socket bridge. --net gives full network instead
# (ask the owner first). --ro PATH shows one more path read-only.
set -eu
BIN="$(cd "$(dirname "$0")" && pwd -P)"
API_HOST=192.168.178.52
API_PORT=8081
DIR="$(cd "$1" && pwd -P)"; shift
extra=(); gitrw=0; net=0
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
  case "$1" in
    --ro) p="$(realpath "$2")"; extra+=(--ro-bind "$p" "$p"); shift 2 ;;
    --git-rw) gitrw=1; shift ;;
    --net) net=1; shift ;;
    *) echo "sandbox.sh: unknown option $1" >&2; exit 2 ;;
  esac
done
[ "${1:-}" = "--" ] && shift
gitro=()
if [ "$gitrw" = 0 ]; then
  # Fail closed: a real .git directory, mounted read-only, so code in the sandbox
  # cannot plant git metadata that runs outside it
  if [ ! -d "$DIR/.git" ] || [ -L "$DIR/.git" ]; then
    echo "sandbox.sh: $DIR/.git must be a real directory (or pass --git-rw for a throwaway clone)" >&2
    exit 2
  fi
  gitro=(--ro-bind "$DIR/.git" "$DIR/.git")
fi
mkdir -p "$HOME/.cache/opencode"
ro=()
for p in "$HOME/.local/bin" "$HOME/.local/lib" "$HOME/.config/opencode" "$HOME/.gitconfig"; do
  [ -e "$p" ] && ro+=(--ro-bind "$p" "$p")
done
RUNDIR="$(mktemp -d /tmp/orch-sbx.XXXXXX)"
bridge_pid=""
cleanup() { [ -n "$bridge_pid" ] && kill "$bridge_pid" 2>/dev/null; rm -rf "$RUNDIR"; }
trap cleanup EXIT
netargs=(); inner=("$@")
if [ "$net" = 0 ]; then
  python3 "$BIN/netbridge.py" unix-to-tcp "$RUNDIR/api.sock" "$API_HOST" "$API_PORT" &
  bridge_pid=$!
  for _ in $(seq 50); do [ -S "$RUNDIR/api.sock" ] && break; sleep 0.1; done
  # The same OpenCode config, but the model API at the bridge
  sed "s#http://$API_HOST:$API_PORT/v1#http://127.0.0.1:$API_PORT/v1#" \
    "$HOME/.config/opencode/opencode.json" > "$RUNDIR/opencode.json"
  netargs=(--unshare-net --bind "$RUNDIR" /run/orch
           --ro-bind "$RUNDIR/opencode.json" "$HOME/.config/opencode/opencode.json")
  inner=(sh -c 'python3 "$0" tcp-to-unix '"$API_PORT"' /run/orch/api.sock & sleep 0.3; exec "$@"' \
         "$BIN/netbridge.py" "$@")
  extra+=(--ro-bind "$BIN/netbridge.py" "$BIN/netbridge.py")
fi
bwrap --die-with-parent --new-session --unshare-pid --unshare-ipc --unshare-uts \
  --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /run \
  --tmpfs "$HOME" "${ro[@]}" \
  --overlay-src "$HOME/.cache/opencode" --tmp-overlay "$HOME/.cache/opencode" \
  --bind "$DIR" "$DIR" "${gitro[@]}" \
  "${netargs[@]}" "${extra[@]}" \
  --unsetenv DBUS_SESSION_BUS_ADDRESS --unsetenv XDG_RUNTIME_DIR --unsetenv SSH_AUTH_SOCK \
  --chdir "$DIR" -- "${inner[@]}"
