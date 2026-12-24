"""GTK 4 / libadwaita front end: windows, wiring, Poppler access."""

import os


def display_blocked() -> bool:
    """GTK aborts inside macOS application registration in the Codex Seatbelt sandbox."""
    return os.environ.get("CODEX_SANDBOX") == "seatbelt"
