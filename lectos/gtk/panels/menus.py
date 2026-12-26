"""Action names, radio choices and menu models shared by the console's popup and menu bar."""

from __future__ import annotations

from gi.repository import Gio, GLib

from lectos.i18n import noop, tr


def _numbers(template: str, *values: int) -> tuple[tuple[str, str], ...]:
    """Choices whose label is ``template`` with ``{n}`` replaced by the value when shown."""
    return tuple((template, str(v)) for v in values)


COLOR_CHOICES = (
    (noop("Red"), "red"), (noop("Yellow"), "yellow"), (noop("Green"), "green"),
    (noop("Blue"), "blue"), (noop("White"), "white"), (noop("Black"), "black"),
)  # fmt: skip
RADIO_MENUS = {  # action -> (submenu title, ((label, value), ...)); titles and labels are translated when shown
    "target": (noop("Lecture length"), _numbers(noop("{n} minutes"), 30, 45, 60, 90, 120)),
    "color": (noop("Pen colour"), COLOR_CHOICES),
    "width": (noop("Pen width"), _numbers(noop("{n} px"), 2, 4, 8, 12, 20)),
    "smooth": (
        noop("Smoothing"),
        ((noop("Off"), "0"), (noop("Low"), "1"), (noop("Medium"), "3"), (noop("High"), "5")),
    ),
    "shape": (
        noop("Shape"),
        (
            (noop("Freehand"), "freehand"),
            (noop("Line"), "line"),
            (noop("Arrow"), "arrow"),
            (noop("Rectangle"), "rect"),
            (noop("Ellipse"), "ellipse"),
        ),
    ),
    "eraser-size": (
        noop("Eraser size"),
        ((noop("Small"), "8"), (noop("Medium"), "14"), (noop("Large"), "30"), (noop("Huge"), "60")),
    ),
    "board-style": (
        noop("Chalkboard background"),
        (
            (noop("Chalk"), "chalk"), (noop("Black"), "black"), (noop("White"), "white"),
            (noop("Ruled"), "ruled"), (noop("Grid"), "grid"),
        ),
    ),
    "laser-color": (noop("Colour"), COLOR_CHOICES[:5]),
    "laser-size": (noop("Size"), _numbers(noop("{n} px"), 5, 9, 14, 22)),
    "laser-style": (noop("Shape"), ((noop("Dot"), "dot"), (noop("Ring"), "ring"), (noop("Cross"), "cross"))),
    "layout": (
        noop("Layout"),
        ((noop("Automatic"), "auto"), (noop("Compact"), "compact"), (noop("Wide"), "wide"), (noop("Drawing"), "draw")),
    ),
    "upcoming": (noop("Upcoming slides"), _numbers(noop("{n}"), 4, 8, 12, 16)),
}  # fmt: skip


def _menu_section(*entries: Gio.MenuItem | tuple[str, Gio.Menu]) -> Gio.Menu:
    menu = Gio.Menu()
    for entry in entries:
        if isinstance(entry, tuple):
            menu.append_submenu(*entry)
        else:
            menu.append_item(entry)
    return menu


def _menu_radios(action: str) -> tuple[str, Gio.Menu]:
    title, choices = RADIO_MENUS[action]
    items = (Gio.MenuItem.new(tr(label).format(n=value), f"win.{action}::{value}") for label, value in choices)
    return tr(title), _menu_section(*items)


def _menu_inline(menu: Gio.Menu, *action_names: str) -> None:
    for action in action_names:  # radio choices shown directly under a heading
        title, choices = RADIO_MENUS[action]
        items = (Gio.MenuItem.new(tr(label).format(n=value), f"win.{action}::{value}") for label, value in choices)
        menu.append_section(tr(title), _menu_section(*items))


def _menu_item(label: str, action: str, accel: str = "") -> Gio.MenuItem:
    item = Gio.MenuItem.new(label, f"win.{action}")
    if accel:
        item.set_attribute_value("accel", GLib.Variant.new_string(accel))  # display only: shown as a key hint
    return item


def model(*, bar: bool = False) -> Gio.Menu:
    """The main menu: everyday actions inline, the rest grouped in submenus. ``bar`` gives the classic menu bar."""
    timer, drawing, laser, view = _tool_menus()
    if bar:
        return _menubar_from(timer, drawing, laser, view)
    return _popup_from(timer, drawing, laser, view)


def _tool_menus() -> tuple[Gio.Menu, Gio.Menu, Gio.Menu, Gio.Menu]:
    """The Timer, Drawing, Laser pointer and View submenus, shared by the popup menu and the menu bar."""
    item = _menu_item
    timer, drawing, laser, view = Gio.Menu(), Gio.Menu(), Gio.Menu(), Gio.Menu()
    timer.append_section(None, _menu_section(
        item(tr("Start or pause"), "timer", "t"), item(tr("Reset"), "timer-reset"),
    ))  # fmt: skip
    timer.append_section(None, _menu_section(_menu_radios("target"), item(tr("Custom length…"), "target-prompt")))
    drawing.append_section(None, _menu_section(
        item(tr("Mouse drawing"), "draw", "d"), item(tr("Eraser"), "eraser", "e"),
        item(tr("Highlighter"), "highlighter"),
    ))  # fmt: skip
    drawing.append_section(None, _menu_section(
        _menu_radios("color"), _menu_radios("width"), _menu_radios("smooth"), _menu_radios("shape"),
        _menu_radios("eraser-size"), _menu_radios("board-style"),
    ))  # fmt: skip
    drawing.append_section(None, _menu_section(
        item(tr("Undo"), "undo", "u"), item(tr("Redo"), "redo", "<Shift>u"), item(tr("Clear slide ink"), "clear"),
        item(tr("Erase all ink"), "clear-all"), item(tr("Restore erased ink"), "restore-all"),
    ))  # fmt: skip
    drawing.append_section(None, _menu_section(
        item(tr("Export annotated PDF"), "export"), item(tr("Export this drawing layer (PNG)"), "export-ink"),
    ))  # fmt: skip
    laser.append_section(None, _menu_section(item(tr("Laser pointer"), "laser", "p"), item(tr("Zoom"), "zoom", "x")))
    _menu_inline(laser, "laser-color", "laser-size", "laser-style")

    view.append_section(None, _menu_section(
        _menu_radios("layout"), _menu_radios("upcoming"), item(tr("Console fullscreen"), "fullscreen", "<Shift>f"),
    ))  # fmt: skip
    view.append_section(None, _menu_section(
        item(tr("Vim keys"), "vim"), item(tr("Show slide for note hits"), "show-slide"),
        item(tr("Menu bar"), "menubar"), item(tr("Time per slide in the overview"), "slide-times"),
    ))  # fmt: skip
    return timer, drawing, laser, view


def _popup_from(timer: Gio.Menu, drawing: Gio.Menu, laser: Gio.Menu, view: Gio.Menu) -> Gio.Menu:
    item = _menu_item
    menu = Gio.Menu()
    menu.append_section(None, _menu_section(
        item(tr("Previous slide"), "prev", "h"), item(tr("Next slide"), "next", "l"),
        item(tr("Go to slide…"), "goto-prompt", "colon"), item(tr("Overview"), "overview", "o"),
        item(tr("Search"), "search", "slash"), item(tr("Quick drawing layout"), "sketch", "s"),
    ))  # fmt: skip
    menu.append_section(tr("Audience"), _menu_section(
        item(tr("Freeze"), "freeze", "z"), item(tr("Blackout"), "blackout", "b"),
        item(tr("Chalkboard"), "board", "<Shift>b"), item(tr("Projector fullscreen"), "projector-fullscreen", "f"),
    ))  # fmt: skip
    menu.append_section(tr("Tools"), _menu_section(
        (tr("Timer"), timer), (tr("Drawing"), drawing), (tr("Laser pointer"), laser), (tr("View"), view),
    ))  # fmt: skip
    menu.append_section(None, _menu_section(
        item(tr("Edit notes of this slide…"), "edit", "<Shift>e"), item(tr("Open…"), "open"),
        item(tr("Settings…"), "settings", "<Shift>s"), item(tr("Help and shortcuts"), "help", "question"),
    ))  # fmt: skip
    return menu


def _menubar_from(timer: Gio.Menu, drawing: Gio.Menu, laser: Gio.Menu, view: Gio.Menu) -> Gio.Menu:
    """File, Go, Audience, Tools, View and Help, built from the same items as the popup menu."""
    item = _menu_item
    bar = Gio.Menu()
    file = _menu_section(
        item(tr("Open…"), "open"), item(tr("Settings…"), "settings", "<Shift>s"),
        item(tr("Export annotated PDF"), "export"), item(tr("Export this drawing layer (PNG)"), "export-ink"),
        item(tr("Quit"), "quit"),
    )  # fmt: skip
    go = _menu_section(
        item(tr("Previous slide"), "prev", "h"), item(tr("Next slide"), "next", "l"),
        item(tr("Go to slide…"), "goto-prompt", "colon"), item(tr("Overview"), "overview", "o"),
        item(tr("Search"), "search", "slash"), item(tr("Quick drawing layout"), "sketch", "s"),
        item(tr("Edit notes of this slide…"), "edit", "<Shift>e"),
    )  # fmt: skip
    audience = _menu_section(
        item(tr("Freeze"), "freeze", "z"), item(tr("Blackout"), "blackout", "b"),
        item(tr("Chalkboard"), "board", "<Shift>b"), item(tr("Projector fullscreen"), "projector-fullscreen", "f"),
    )  # fmt: skip
    tools = _menu_section((tr("Timer"), timer), (tr("Drawing"), drawing), (tr("Laser pointer"), laser))
    for title, menu in (
        (tr("File"), file), (tr("Go"), go), (tr("Audience"), audience), (tr("Tools"), tools), (tr("View"), view),
        (tr("Help"), _menu_section(item(tr("Help and shortcuts"), "help", "question"))),
    ):  # fmt: skip
        bar.append_submenu(title, menu)
    return bar
