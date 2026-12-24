from pathlib import Path

import pytest
from gi.repository import Gdk, Gio, Gtk

from lectos import state
from lectos.gtk.widgets import start
from lectos.gtk.widgets.start import StartWindow


@pytest.fixture
def started(application):
    calls: list[tuple[Path, Path | None]] = []
    window = StartWindow(application, lambda pdf, notes: calls.append((pdf, notes)))
    yield window, calls
    window.destroy()


@pytest.fixture
def deck(tmp_path):
    for name in ("slides.pdf", "slides.tex", "notes.md"):
        (tmp_path / name).touch()
    return tmp_path


def test_open_immediately_with_explicit_or_discovered_notes(started, deck) -> None:
    window, calls = started
    pdf, tex, md = deck / "slides.pdf", deck / "slides.tex", deck / "notes.md"
    assert not calls
    for paths, notes in [([pdf], tex), ([deck], tex), ([md, pdf], md), ([pdf, md], md), ([md], md), ([tex], tex)]:
        assert window._apply_drop(paths)
        assert calls.pop() == (pdf, notes)


def test_notes_wait_for_a_pdf_when_no_clear_match_exists(started, tmp_path) -> None:
    window, calls = started
    md = tmp_path / "talk.md"
    md.touch()
    assert window._apply_drop([md])
    assert not calls
    assert md.name in window.hint.get_text()
    pdf = tmp_path / "one.pdf"
    pdf.touch()
    (tmp_path / "two.pdf").touch()
    assert window._apply_drop([md])
    assert not calls
    assert window._apply_drop([pdf])
    assert calls == [(pdf, md)]
    match = md.with_suffix(".pdf")
    match.touch()
    assert window._apply_drop([md])
    assert calls[-1] == (match, md)


def test_invalid_selections_do_not_launch(started, deck) -> None:
    window, calls = started
    empty = deck / "empty"
    empty.mkdir()
    assert not window._apply_drop([empty])
    assert "no PDF" in window.hint.get_text()
    pdf, tex, md = deck / "slides.pdf", deck / "slides.tex", deck / "notes.md"
    other = deck / "other.txt"
    other.touch()
    for paths in ([], [pdf, pdf], [tex, md], [other, pdf], [pdf, md, tex]):
        assert not window._apply_drop(paths)
    assert not calls


def test_local_drops_only(started, deck) -> None:
    window, calls = started
    pdf = Gio.File.new_for_path(str(deck / "slides.pdf"))
    remote = Gio.File.new_for_uri("https://example.test/a.md")
    assert not window._drop_files(None, object(), 0, 0)
    for files in ([pdf, remote], [pdf] * 3):
        assert not window._drop_files(None, Gdk.FileList.new_from_array(files), 0, 0)
    assert window._drop_files(None, Gdk.FileList.new_from_array([pdf]), 0, 0)
    assert calls == [(deck / "slides.pdf", deck / "slides.tex")]


def test_open_action_uses_one_dialog_for_files_and_current_folder(started, deck, wait_for) -> None:
    window, calls = started
    window.present()
    state.remember_folder(deck)
    for response in (Gtk.ResponseType.CANCEL, start.OPEN_FOLDER, Gtk.ResponseType.ACCEPT):
        window.activate_action("win.open", None)
        dialog = next(w for w in Gtk.Window.list_toplevels() if isinstance(w, Gtk.FileChooserDialog))
        assert dialog.get_select_multiple()
        assert dialog.get_filters().get_n_items() == 1
        assert wait_for(lambda d=dialog: d.get_current_folder() and Path(d.get_current_folder().get_path()) == deck)
        if response == Gtk.ResponseType.ACCEPT:
            dialog.set_file(Gio.File.new_for_path(str(deck / "notes.md")))
            assert wait_for(lambda d=dialog: d.get_file() and d.get_file().get_basename() == "notes.md")
        dialog.get_widget_for_response(response).emit("clicked")
        if response == Gtk.ResponseType.CANCEL:
            assert not calls
        else:
            notes = "slides.tex" if response == start.OPEN_FOLDER else "notes.md"
            assert wait_for(lambda: bool(calls))
            assert calls.pop() == (deck / "slides.pdf", deck / notes)
            assert state.last_folder() == deck


def test_picker_rejects_an_empty_selection(started) -> None:
    window, calls = started
    dialog = Gtk.FileChooserDialog()
    start._picked(dialog, start.OPEN_FOLDER, window._apply_drop)
    assert not calls


def test_the_default_window_shows_everything_without_scrolling_and_may_shrink(started) -> None:
    window, _calls = started
    scroller = window.get_content().get_content()
    assert isinstance(scroller, Gtk.ScrolledWindow)
    _minimum, natural, _b, _l = scroller.get_child().measure(Gtk.Orientation.VERTICAL, 420)
    header = 60
    assert natural + header <= window.get_default_size()[1]
    assert scroller.get_propagate_natural_height() is False
    assert scroller.get_policy()[0] == Gtk.PolicyType.NEVER
