#!/usr/bin/env bash
# Smoke-test a fresh install and an in-place upgrade without touching the user's pipx home.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
export HOME="$temp" PIPX_HOME="$temp/pipx" PIPX_BIN_DIR="$temp/bin" PIPX_MAN_DIR="$temp/man"
export XDG_DATA_HOME="$temp/data" XDG_STATE_HOME="$temp/state" XDG_CACHE_HOME="$temp/cache" XDG_CONFIG_HOME="$temp/config"
export PATH="$PIPX_BIN_DIR:$PATH"
for pass in install upgrade; do
    echo "Checking $pass"
    timeout 120 "$root/scripts/install.sh"
    for tool in lectos lectos-tui; do
        timeout 10 "$PIPX_BIN_DIR/$tool" --help >/dev/null
        cmp "$root/man/$tool.1" "$XDG_DATA_HOME/man/man1/$tool.1"
    done
    "$PIPX_HOME/venvs/lectos/bin/python" -I -c 'from lectos.gtk.app import Launcher'
done
