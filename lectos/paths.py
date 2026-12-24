"""File name and file helpers. No GUI code."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

MAX_TRIES = 1000


def unique(path: Path) -> Path:
    """``path`` itself if free, else ``name-2.ext``, ``name-3.ext``, ...: never an existing file."""
    if not path.exists():
        return path
    for n in range(2, MAX_TRIES):
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise OSError(f"no free name next to {path}")


NOTES_SUFFIXES = (".tex", ".md")
GENERIC_NOTES = ("notes.tex", "notes.md")


def notes_for(pdf: Path, extra: Sequence[str] = ()) -> Path | None:
    """Notes next to the slides: ``slides.tex`` or ``slides.md``, else ``notes.tex``, ``notes.md`` or one of the
    ``extra`` file names (``[files] notes_names``) in the folder."""
    names = [pdf.with_suffix(suffix).name for suffix in NOTES_SUFFIXES] + list(GENERIC_NOTES) + list(extra)
    return next((found for name in names if (found := pdf.with_name(name)).is_file()), None)


def discover(folder: Path, extra: Sequence[str] = ()) -> tuple[Path, Path | None] | None:
    """The slides in a folder and their notes: the first PDF that has notes, else the first PDF by name."""
    pdfs = sorted(p for p in folder.glob("*.pdf") if p.is_file())
    for pdf in pdfs:
        notes = notes_for(pdf, extra)
        if notes is not None:
            return pdf, notes
    return (pdfs[0], None) if pdfs else None


def write_atomic(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` so a reader never sees a half-written file (creates the folder)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".lectos-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def slides_for(notes: Path) -> Path | None:
    """Pair notes with a matching PDF, or the only PDF in the directory."""
    match = notes.with_suffix(".pdf")
    if match.is_file():
        return match
    pdfs = (p for p in notes.parent.iterdir() if p.suffix.lower() == ".pdf" and p.is_file())
    first = next(pdfs, None)
    return first if next(pdfs, None) is None else None
