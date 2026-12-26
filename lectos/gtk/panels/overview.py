"""Recycled slide tiles. Only currently bound items own labels and drawing areas."""

from __future__ import annotations

from collections.abc import Callable

import cairo
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from lectos.gtk.panels.signals import Signals
from lectos.gtk.pdfdoc import PdfDoc
from lectos.model.deck import SlideTimes, format_seconds

THUMB_W, THUMB_H = 200, 125


class Overview(Gtk.ScrolledWindow):
    def __init__(
        self, doc: PdfDoc, times: SlideTimes, preview: Callable[[int], None], choose: Callable[[int], None]
    ) -> None:
        super().__init__()
        self._signals = Signals()
        self.doc, self.times = doc, times
        self.version = -1
        self.show_times = False
        self.labels: dict[Gtk.Label, int] = {}
        self.selection = Gtk.SingleSelection(autoselect=False)
        self._signals.connect(self.selection, "notify::selected", self._selected, preview)
        factory = Gtk.SignalListItemFactory()
        self._signals.connect(factory, "setup", self._setup)
        self._signals.connect(factory, "bind", self._bind)
        self._signals.connect(factory, "unbind", self._unbind)
        self.grid = Gtk.GridView(
            model=self.selection, factory=factory, min_columns=1, max_columns=12, valign=Gtk.Align.START
        )
        self._signals.connect(self.grid, "activate", lambda _, position: choose(position))
        self.set_child(self.grid)
        self._syncing = False

    def release(self) -> None:
        self.grid.set_model(None)
        self._signals.clear()

    def _selected(self, selection: Gtk.SingleSelection, _prop: object, preview: Callable[[int], None]) -> None:
        if not self._syncing:
            preview(selection.get_selected())

    def open_at(self, page: int, show_times: bool) -> None:
        self._syncing = True
        if self.version != self.doc.version:
            self.version = self.doc.version
            self.selection.set_model(Gtk.StringList.new([str(i + 1) for i in range(self.doc.pages)]))
        self.selection.set_selected(page)
        self._syncing = False
        self.refresh(show_times)

    def refresh(self, show_times: bool) -> None:
        self.show_times = show_times
        for label, page in self.labels.items():
            label.set_label(self.caption(page))

    def caption(self, page: int) -> str:
        seconds = self.times.of(page)
        return f"{page + 1}  {format_seconds(seconds)}" if self.show_times and seconds >= 1 else str(page + 1)

    def _setup(self, _factory: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
        area = Gtk.DrawingArea(content_width=THUMB_W, content_height=THUMB_H)
        tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        tile.append(area)
        tile.append(Gtk.Label())
        item.set_child(tile)

    def _bind(self, _factory: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
        page = item.get_position()
        tile = item.get_child()
        label = tile.get_last_child()
        self.labels[label] = page
        label.set_label(self.caption(page))
        tile.get_first_child().set_draw_func(self._draw, page)

    def _unbind(self, _factory: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
        item.get_child().get_first_child().set_draw_func(None)
        del self.labels[item.get_child().get_last_child()]

    def _draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int, page: int) -> None:
        if page < self.doc.pages:
            cr.set_source_surface(self.doc.thumbnail(page, width, height))
            cr.paint()
