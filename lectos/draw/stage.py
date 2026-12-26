"""What the audience sees: a slide or the chalkboard, plus its ink and the laser. Shared by both windows."""

from __future__ import annotations

import math
from pathlib import Path
from threading import Event
from typing import Protocol

import cairo

from lectos.draw import render
from lectos.model.deck import Deck
from lectos.model.ink import BOARD_LAYER, Ink, slide_layer
from lectos.model.links import Link
from lectos.model.style import LaserStyle

PNG_MIN_WIDTH = 1920  # pixels: an exported drawing layer is at least this wide


class Slides(Protocol):
    """The part of ``PdfDoc`` the stage needs."""

    def page_size(self, page: int) -> tuple[float, float]:
        """Width and height of the page in points."""

    def paint(self, cr: cairo.Context, page: int) -> None:
        """Paint the page in its own coordinate space."""

    def links(self, page: int) -> list[Link]:
        """Clickable areas of the page, in page points with the origin top-left."""

    def draw(self, cr: cairo.Context, page: int, width: int, height: int) -> tuple[float, float, float]:
        """Paint the page fitted to the area and return the fit used."""


def _keep_inside(low: float, high: float, span: float, center: float) -> float:
    """Centre of a window ``span`` wide that stays within [low, high]; a window wider than that centres it."""
    if high - low <= span:
        return (low + high) / 2
    return min(max(center, low + span / 2), high - span / 2)


class Stage:
    """Draws ``page`` as a slide, or the chalkboard when ``deck.board`` is on."""

    def __init__(self, doc: Slides, deck: Deck, ink: Ink, laser: LaserStyle | None = None) -> None:
        self.doc, self.deck, self.ink = doc, deck, ink
        self.laser = laser or LaserStyle()

    def layer(self, page: int) -> str:
        """Ink layer being shown for ``page``."""
        return BOARD_LAYER if self.deck.board else slide_layer(page)

    def size(self, page: int) -> tuple[float, float]:
        """Logical size of what is shown; ink and laser coordinates live in this space."""
        return render.BOARD_SIZE if self.deck.board else self.doc.page_size(page)

    def fit(self, page: int, width: int, height: int) -> tuple[float, float, float]:
        """Scale and offsets of what is shown inside an area, magnified when the deck is zoomed."""
        scale, ox, oy = render.fit(*self.size(page), width, height)
        zoom = self.deck.zoom
        if zoom == 1.0:
            return scale, ox, oy
        cx, cy = self._zoom_center(page, width, height)
        return scale * zoom, (ox - cx) * zoom + width / 2, (oy - cy) * zoom + height / 2

    def _zoom_center(self, page: int, width: int, height: int) -> tuple[float, float]:
        """The unzoomed area point that stays in the middle, kept inside the content where it can be."""
        pw, ph = self.size(page)
        scale, ox, oy = render.fit(pw, ph, width, height)
        fx, fy = self.deck.zoom_at
        zoom = self.deck.zoom
        return (
            _keep_inside(ox, ox + pw * scale, width / zoom, ox + fx * pw * scale),
            _keep_inside(oy, oy + ph * scale, height / zoom, oy + fy * ph * scale),
        )

    def draw(self, cr: cairo.Context, page: int, width: int, height: int) -> tuple[float, float, float]:
        """Paint the shown content with its ink and the laser dot; return the fit used."""
        if width <= 0 or height <= 0:  # an area squeezed to nothing has nothing to paint
            return self.fit(page, 1, 1)
        zoom = self.deck.zoom
        if zoom != 1.0:  # magnify around the chosen point; the content is then fitted as usual inside this
            cx, cy = self._zoom_center(page, width, height)
            cr.translate(width / 2, height / 2)
            cr.scale(zoom, zoom)
            cr.translate(-cx, -cy)
        fit = (
            render.draw_board(cr, width, height, self.deck.board_style)
            if self.deck.board
            else self.doc.draw(cr, page, width, height)
        )
        scale = fit[0] * zoom  # pen width and laser size stay constant on screen
        render.draw_strokes(cr, self.ink.strokes(self.layer(page)), scale)
        if self.deck.laser is not None:
            render.draw_laser(cr, self.deck.laser, self.size(page), scale, self.laser)
        return self.fit(page, width, height)

    def to_layer(self, page: int, width: int, height: int, x: float, y: float) -> tuple[float, float]:
        """Convert widget coordinates to layer coordinates."""
        scale, ox, oy = self.fit(page, width, height)
        return (x - ox) / scale, (y - oy) / scale

    def to_fraction(self, page: int, width: int, height: int, x: float, y: float) -> tuple[float, float] | None:
        """Widget coordinates as fractions of the shown content, or None outside it."""
        lx, ly = self.to_layer(page, width, height, x, y)
        pw, ph = self.size(page)
        fx, fy = lx / pw, ly / ph
        return (fx, fy) if 0 <= fx <= 1 and 0 <= fy <= 1 else None

    def export_ink_png(self, path: Path, page: int) -> None:
        """Write the drawing layer of what is shown for ``page`` alone, on a transparent background."""
        width, height = self.size(page)
        scale = max(1.0, PNG_MIN_WIDTH / width)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(width * scale), math.ceil(height * scale))
        render.draw_strokes(cairo.Context(surface), self.ink.strokes(self.layer(page)), scale)
        surface.write_to_png(str(path))

    def export_pdf(self, path: Path, *, cancel: Event | None = None) -> int:
        """Write every slide with its ink to a new PDF (plus the chalkboard if it has ink); returns the page count."""
        first = self.doc.page_size(0)
        with cairo.PDFSurface(str(path), *first) as surface:
            return self._write_pages(surface, cancel)

    def _write_pages(self, surface: cairo.PDFSurface, cancel: Event | None) -> int:
        cr = cairo.Context(surface)
        pages = 0
        for page in range(self.deck.pages):
            if cancel is not None and cancel.is_set():
                raise InterruptedError
            surface.set_size(*self.doc.page_size(page))
            self.doc.paint(cr, page)
            render.draw_strokes(cr, self.ink.strokes(slide_layer(page)), 1.0)
            cr.show_page()
            pages += 1
        if self.ink.strokes(BOARD_LAYER):
            surface.set_size(*render.BOARD_SIZE)
            cr.save()
            render.draw_board(cr, int(render.BOARD_SIZE[0]), int(render.BOARD_SIZE[1]), self.deck.board_style)
            render.draw_strokes(cr, self.ink.strokes(BOARD_LAYER), 1.0)
            cr.restore()
            cr.show_page()
            pages += 1
        return pages
