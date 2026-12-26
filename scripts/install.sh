#!/usr/bin/env bash
# Install or update this checkout for the current user without replacing a working pipx environment.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
venv="$(pipx environment --value PIPX_LOCAL_VENVS)/lectos"
python="${LECTOS_PYTHON:-/usr/bin/python3.13}"
if [[ -d "$venv" ]]; then
    python="$venv/bin/python"
fi

# Check the actual interpreter before changing the installation.
"$python" - <<'PY'
import sys
if sys.version_info < (3, 13):
    sys.exit("lectos requires Python 3.13 or newer")
import cairo
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Poppler", "0.18")
from gi.repository import Adw, Gtk, Poppler
if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 4):
    sys.exit("lectos requires libadwaita 1.4 or newer")
PY

if [[ -d "$venv" ]]; then
    pipx runpip lectos install --force-reinstall --no-deps "$root"
else
    pipx install --python "$python" --system-site-packages "$root"
fi
"$root/scripts/install_man.sh"
