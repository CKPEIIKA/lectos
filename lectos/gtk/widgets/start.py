"""Presentation picker shared by the welcome window and the presenter console."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk

from lectos import state
from lectos.gtk.panels.signals import Signals
from lectos.i18n import tr
from lectos.paths import NOTES_SUFFIXES, discover, notes_for, slides_for

SLIDES_ICON = "lectos"
MAX_FILES = 2


def local_paths(files: Sequence[Gio.File]) -> list[Path]:
    """Reject the entire selection if any item is remote."""
    if not 1 <= len(files) <= MAX_FILES:
        return []
    paths = [file.get_path() for file in files]
    return [Path(path) for path in paths] if all(paths) else []


def dropped_paths(value: object) -> list[Path]:
    return local_paths(value.get_files()) if isinstance(value, Gdk.FileList) else []


def selection(paths: list[Path]) -> tuple[Path | None, Path | None]:
    """Accept at most one PDF and one notes file, in either order."""
    slides = [p for p in paths if p.suffix.lower() == ".pdf" and p.is_file()]
    notes = [p for p in paths if p.suffix.lower() in NOTES_SUFFIXES and p.is_file()]
    if len(slides) > 1 or len(notes) > 1 or len(slides) + len(notes) != len(paths):
        return None, None
    return next(iter(slides), None), next(iter(notes), None)


OPEN_FOLDER = 1


def choose_files(parent: Gtk.Window, folder: Path | None, apply: Callable[[list[Path]], bool]) -> None:
    """Gtk.FileDialog separates folders and files. A chooser dialog supports both actions together."""
    dialog = Gtk.FileChooserDialog(
        title=tr("Open a presentation"),
        transient_for=parent,
        modal=True,
        destroy_with_parent=True,
        action=Gtk.FileChooserAction.OPEN,
        select_multiple=True,
    )
    dialog.add_button(tr("Cancel"), Gtk.ResponseType.CANCEL)
    dialog.add_button(tr("Open This Folder"), OPEN_FOLDER)
    dialog.add_button(tr("Open"), Gtk.ResponseType.ACCEPT)
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)
    supported = Gtk.FileFilter(name="*.pdf, *.md, *.tex")
    for suffix in (".pdf", *NOTES_SUFFIXES):
        supported.add_suffix(suffix[1:])
    dialog.add_filter(supported)
    dialog.set_current_folder(Gio.File.new_for_path(str(folder or Path.home())))
    dialog.connect("response", _picked, apply)
    dialog.present()


def _picked(dialog: Gtk.FileChooserDialog, response: int, apply: Callable[[list[Path]], bool]) -> None:
    if response == OPEN_FOLDER:
        folder = dialog.get_current_folder()
        paths = local_paths([folder]) if folder else []
    elif response == Gtk.ResponseType.ACCEPT:
        files = dialog.get_files()
        paths = local_paths(list(files)) if files.get_n_items() <= MAX_FILES else []
    else:
        dialog.destroy()
        return
    dialog.destroy()
    if apply(paths):
        state.remember_folder(paths[0] if paths[0].is_dir() else paths[0].parent)


class StartWindow(Adw.ApplicationWindow):
    """Open a presentation immediately once the slides are known."""

    def __init__(
        self, app: Gtk.Application, on_start: Callable[[Path, Path | None], None], notes_names: Sequence[str] = ()
    ) -> None:
        super().__init__(application=app, title="lectos", default_width=460, default_height=420)
        self._signals = Signals()
        self._signals.until_close(self)
        self.on_start = on_start
        self.notes_names = notes_names
        self.notes: Path | None = None
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER, margin_top=16, margin_bottom=16
        )
        box.append(Gtk.Image(icon_name=SLIDES_ICON, pixel_size=80))
        box.append(Gtk.Label(label=tr("Open a presentation"), css_classes=["title-1"]))
        self.hint = Gtk.Label(
            label=tr("Open a PDF, notes (.md or .tex), both files, or a folder."),
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        box.append(self.hint)
        action = Gio.SimpleAction.new("open", None)
        self._signals.connect(action, "activate", lambda *_: self._choose())
        self.add_action(action)
        self.button = Gtk.Button(
            label=tr("Open…"), action_name="win.open", halign=Gtk.Align.CENTER, css_classes=["suggested-action", "pill"]
        )
        box.append(self.button)
        page = Gtk.ScrolledWindow(
            child=Adw.Clamp(child=box, maximum_size=400, margin_start=16, margin_end=16),
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
        toolbar = Adw.ToolbarView(content=page)
        toolbar.add_top_bar(Adw.HeaderBar())
        self.set_content(toolbar)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        self._signals.connect(drop, "drop", self._drop_files)
        self.add_controller(drop)

    def _choose(self) -> None:
        folder = self.notes.parent if self.notes else state.last_folder()
        choose_files(self, folder, self._apply_drop)

    def _drop_files(self, _target: Gtk.DropTarget, value: object, _x: float, _y: float) -> bool:
        return self._apply_drop(dropped_paths(value))

    def _apply_drop(self, paths: list[Path]) -> bool:
        if len(paths) == 1 and paths[0].is_dir():
            found = discover(paths[0], self.notes_names)
            if found is None:
                self.hint.set_text(tr("no PDF in {folder}").format(folder=paths[0]))
                return False
            self.on_start(*found)
            return True
        pdf, notes = selection(paths)
        if notes and not pdf:
            self.notes = notes
            pdf = slides_for(notes)
            if not pdf:
                self.hint.set_text(tr("Choose a PDF for {name}.").format(name=notes.name))
                self.button.set_label(tr("Choose the slides"))
                return True
        if not pdf:
            self.hint.set_text(tr("Choose one PDF, one notes file, or both."))
            return False
        self.on_start(pdf, notes or self.notes or notes_for(pdf, self.notes_names))
        return True
