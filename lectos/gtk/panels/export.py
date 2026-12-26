"""One PDF export per console, with a private document and a snapshot of the drawing layers."""

from __future__ import annotations

import errno
import shutil
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

import cairo
from gi.repository import GLib

from lectos.draw.stage import Stage
from lectos.gtk.pdfdoc import PdfDoc
from lectos.i18n import tr
from lectos.model.deck import Deck
from lectos.model.ink import Ink
from lectos.paths import unique


def publish(temp: Path, target: Path) -> None:
    """Publish without clobbering a competing writer, including on removable drives."""
    try:
        target.hardlink_to(temp)
    except OSError as exc:
        if exc.errno not in (errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS):
            raise
        # A filesystem without links can still create an exclusive destination.
        with temp.open("rb") as source, target.open("xb") as output:
            try:
                shutil.copyfileobj(source, output)
                output.flush()
            except OSError:
                target.unlink(missing_ok=True)
                raise


class PdfExport:
    def __init__(self, doc: PdfDoc, stage: Stage, report: Callable[[str], None]) -> None:
        self.doc, self.stage, self.report = doc, stage, report
        self._cancel = Event()
        self._busy = False

    def start(self, base: Path) -> None:
        self.report(tr("Exporting PDF…"))
        if self._busy:
            return
        ink = Ink()
        ink.layers = deepcopy(self.stage.ink.layers)
        deck = Deck(self.doc.pages)
        deck.board_style = self.stage.deck.board_style
        self._busy = True
        args = (base, self.doc.notes_side or "none", self.doc.stamp, deck, ink)
        Thread(target=self._run, args=args, name="lectos-export").start()

    def cancel(self) -> None:
        self._cancel.set()

    def _run(self, base: Path, side: str, stamp: int, deck: Deck, ink: Ink) -> None:
        try:
            doc = PdfDoc(self.doc.path, side)
            if doc.stamp != stamp or doc.pages != deck.pages:
                raise OSError(tr("Slides changed. Export again after reload."))
            with TemporaryDirectory(dir=base.parent, prefix=".lectos-") as folder:
                temp = Path(folder) / "export.pdf"
                pages = Stage(doc, deck, ink).export_pdf(temp, cancel=self._cancel)
                if self._cancel.is_set():
                    return
                target = unique(base)
                publish(temp, target)
            message = tr("wrote {path} ({pages} pages)").format(path=target, pages=pages)
        except (OSError, GLib.Error, cairo.Error) as exc:
            message = tr("export failed: {error}").format(error=exc)
        GLib.idle_add(self._finished, message)

    def _finished(self, message: str) -> bool:
        self._busy = False
        if not self._cancel.is_set():
            self.report(message)
        return False
