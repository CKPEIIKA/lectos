"""Poppler command-line tools and chafa for the terminal console: page count, text, previews."""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import struct
import subprocess
import tempfile
import termios
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TOOL_TIMEOUT_S = 60.0
PREVIEW_PIXELS = 720
PREVIEW_CACHE = 12
# Never let chafa query or write to the terminal we are drawing on: probe replies would arrive as keystrokes.
CHAFA_ARGS = ("chafa", "--probe", "off", "--polite", "on", "--passthrough", "none", "--animate", "off")
TEXT_CACHE = 2
FORM_FEED = "\f"
_CURSOR_RE = re.compile(r"\x1b\[\?25[lh]")


class PdfToolError(RuntimeError):
    """Raised when a poppler tool or chafa fails."""


def _run(args: list[str]) -> bytes:
    try:
        result = subprocess.run(
            args, capture_output=True, stdin=subprocess.DEVNULL, timeout=TOOL_TIMEOUT_S, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PdfToolError(f"{args[0]} failed: {exc}") from exc
    if result.returncode != 0:
        raise PdfToolError(f"{args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def page_count(pdf: Path) -> int:
    """Number of pages, from ``pdfinfo``."""
    for line in _run(["pdfinfo", "--", str(pdf)]).decode(errors="replace").splitlines():
        if line.startswith("Pages:"):
            return int(line.split(":", 1)[1])
    raise PdfToolError(f"cannot determine page count of {pdf}")


@lru_cache(maxsize=TEXT_CACHE)
def _texts(pdf: Path, mtime_ns: int) -> tuple[str, ...]:
    pages = _run(["pdftotext", "-layout", str(pdf), "-"]).decode(errors="replace").split(FORM_FEED)
    return tuple(pages[:-1] if pages and not pages[-1].strip() else pages)


def page_texts(pdf: Path) -> tuple[str, ...]:
    """Text of every page, extracted once per file version."""
    return _texts(pdf, pdf.stat().st_mtime_ns)


def previews_available() -> bool:
    """True when both ``pdftoppm`` and ``chafa`` are installed."""
    return shutil.which("pdftoppm") is not None and shutil.which("chafa") is not None


@dataclass(frozen=True)
class Graphic:
    """One opaque Chafa image, kept out of text wrapping and clipping."""

    data: str


def preview_format() -> str:
    """Select a format from explicit terminal identifiers without sending queries."""
    if os.getenv("LECTOS_PREVIEW") == "off":
        return "off"
    if os.getenv("TMUX") or os.getenv("STY"):
        return "symbols"
    term = os.getenv("TERM")
    default = {"xterm-kitty": "kitty", "foot": "sixels", "foot-extra": "sixels"}.get(term, "symbols")
    return os.getenv("LECTOS_PREVIEW", default)


def _size(mode: str, cols: int, rows: int) -> tuple[int, int]:
    if mode != "sixels":
        return cols, rows
    # Chafa on a pipe assumes 10 x 20 px cells. Sixel coordinates are absolute pixels.
    try:
        h, w, px, py = struct.unpack("HHHH", fcntl.ioctl(1, termios.TIOCGWINSZ, bytes(8)))
    except OSError:
        return 0, 0
    return min(PREVIEW_PIXELS // 10, cols * px // max(w, 1) // 10), min(
        PREVIEW_PIXELS // 20, rows * py // max(h, 1) // 20
    )


@lru_cache(maxsize=PREVIEW_CACHE)
def _preview(pdf: Path, mtime_ns: int, page: int, cols: int, rows: int, *, mode: str) -> tuple[str, ...] | Graphic:
    with tempfile.TemporaryDirectory(prefix="lectos-") as tmp:
        root = Path(tmp) / "p"
        number = str(page + 1)
        _run(
            [
                "pdftoppm",
                "-png",
                "-scale-to",
                str(PREVIEW_PIXELS),
                "-f",
                number,
                "-l",
                number,
                "-singlefile",
                str(pdf),
                str(root),
            ]
        )
        args = [*CHAFA_ARGS, "-f", mode, "-s", f"{cols}x{rows}"]
        if mode == "symbols":
            args.extend(["--colors", "full"])
        out = _run([*args, str(root.with_suffix(".png"))])
    data = _CURSOR_RE.sub("", out.decode(errors="replace"))
    if mode != "symbols":
        return Graphic(data.rstrip("\r\n"))
    return tuple(data.splitlines())


def preview(pdf: Path, page: int, cols: int, rows: int) -> list[str] | Graphic:
    """Render a page inside a rectangle measured in terminal cells."""
    mode = preview_format()
    width, height = _size(mode, cols, rows)
    if not width or not height or mode not in ("kitty", "sixels", "symbols"):
        mode, width, height = "symbols", cols, rows
    result = _preview(pdf, pdf.stat().st_mtime_ns, page, width, height, mode=mode)
    return result if isinstance(result, Graphic) else list(result)
