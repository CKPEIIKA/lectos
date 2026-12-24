"""Presenter console: preview, notes with math, timer, overview, search, vim keys."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from lectos.config import Header, Options
from lectos.control import commands, search
from lectos.control.keys import Vim
from lectos.control.toolcmds import TOOL_FLAG_MESSAGES, Tools
from lectos.draw.stage import Stage
from lectos.gtk.inkinput import InkInput
from lectos.gtk.pdfdoc import PdfDoc
from lectos.gtk.widgets import css, start
from lectos.gtk.widgets.drawbar import DrawBar
from lectos.gtk.widgets.links import LinkInput, launch
from lectos.gtk.widgets.notesedit import NotesEditor
from lectos.gtk.widgets.settings import SettingsWindow
from lectos.i18n import noop, tr
from lectos.model import header as header_items
from lectos.model import layout as layouts
from lectos.model.deck import SlideTimes, Timer, format_seconds, parse_minutes, schedule_summary
from lectos.model.ink import COLORS
from lectos.notes import markdown, mathimg
from lectos.notes.beamer import open_notes
from lectos.notes.markdown import NotesError, NotesSource, Section
from lectos.paths import discover, unique
from lectos.projectors.projection import COMMAND_CAPS, Projector, apply_caps

SCROLL_STEP = 60.0
THUMB_W, THUMB_H = 200, 125
SMALL_H = 130
WIDE_ROW_H = 220
WIDE_SLIDE_SHARE = 0.58
PANE_TOLERANCE_PX = 8
ALT_KEYS = (Gdk.KEY_Alt_L, Gdk.KEY_Alt_R)
NOTES_MIN_PX = 240  # the notes pane never shrinks below this, whatever splitter position was saved
TOAST_S = 3
RESIZE_DEBOUNCE_MS = 120
TOGGLE_CSS = {  # header toggles that light up while active
    "freeze": "suggested-action", "blackout": "destructive-action", "board": "suggested-action",
    "laser": "suggested-action", "draw": "suggested-action", "eraser": "suggested-action",
    "highlighter": "suggested-action", "sketch": "suggested-action",
}  # fmt: skip
BANNERS = (  # (state, style class, title, button, command that turns it off); title and button are translated
    (
        "freeze",
        "warning",
        noop("Projector frozen on slide {page}: the audience does not see what you view"),
        noop("Unfreeze"),
        "freeze off",
    ),
    ("blackout", "error", noop("Projector is blacked out"), noop("Restore"), "blackout off"),
    ("board", "accent", noop("The audience sees the chalkboard"), noop("Back to slides"), "board off"),
)
COLOR_WORDS = (noop("red"), noop("yellow"), noop("green"), noop("blue"), noop("white"), noop("black"))  # for tr()
BOARD_WORDS = (noop("chalk"), noop("ruled"), noop("grid"))  # board style names, shown through tr()
SEARCH_PANEL_H = 260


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

ACCENT_RGB = (0.27, 0.53, 1.0)
LIVE_RGB = (0.9, 0.15, 0.15)
TICK_MS = 500
HEADING_SCALE = {"h1": 1.6, "h2": 1.35, "h3": 1.15}
TAGS = {
    "bold": {"weight": Pango.Weight.BOLD},
    "italic": {"style": Pango.Style.ITALIC},
    "code": {"family": "monospace"},
    "raw": {"family": "monospace", "foreground": "#a33"},
    "hit": {"background": "#ffee0066"},
    "current": {"paragraph_background": "#4488ff22"},
}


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


class ConsoleWindow(Adw.ApplicationWindow):
    """The presenter's window. Owns the timer, notes view, and the keyboard."""

    def __init__(
        self,
        app: Gtk.Application,
        stage: Stage,
        *,
        doc: PdfDoc,
        projector: Projector,
        notes: NotesSource | None,
        options: Options,
    ) -> None:
        super().__init__(
            application=app,
            title=tr("lectos console - {name}").format(name=doc.path.name),
            icon_name="lectos",
            default_width=940,
            default_height=800,
        )
        self.stage, self.doc, self.deck, self.ink = stage, doc, stage.deck, stage.ink
        self.projector, self.notes = projector, notes
        self.tools = Tools(self.ink, self.deck, stage.laser, options.zoom_factor)
        self.timer = Timer(target_min=options.target_min)
        self.times = SlideTimes()
        self.slide_times_on = options.slide_timers
        self.vim = Vim(options.keys)
        self.vim_on = options.vim
        self.show_slide_on = True
        self.layout_mode = options.layout
        self.layout_active = layouts.COMPACT
        self.previous, self.upcoming = options.previous, options.upcoming
        self.hidden = set(options.hidden)
        self._alt_alone = False
        self._alive = True  # False once the window is gone: deferred callbacks must not touch its widgets
        self.palette = options.drawing.palette
        self.notes_names = options.notes_names
        self.options = options
        self.on_replace_slides: Callable[[Path, Path | None], str | None] | None = None
        self.hits: list[search.Hit] = []
        self.hit = -1
        self.dirty = False
        self.last_message = ""
        self._init_widget_state()
        self._commands = self._build_commands()
        self._build(options)
        self.deck.subscribe(self._on_deck)
        self.ink.subscribe(self._on_ink)
        self._tick_source = GLib.timeout_add(TICK_MS, self._tick)
        self.connect("destroy", self._on_destroy)
        self.connect("close-request", lambda *_: self._on_destroy() or False)  # closing destroys it right after
        self.poll_notes()
        self._on_deck()

    def _init_widget_state(self) -> None:
        """Bookkeeping for widgets and caches that are filled in while the window is built."""
        self._toast: Adw.Toast | None = None
        self._banners: dict[str, Adw.Banner] = {}
        self._help_page: Gtk.Widget | None = None
        self._resize_pending = False
        self._overview_origin: int | None = None
        self._overview_busy = False
        self._thumb_labels: list[Gtk.Label] = []
        self._pane: dict[str, int] = {}
        self._sections: list[Section] = []
        self._textures: dict[mathimg.Formula, Gdk.Texture] = {}
        self._notes_mtime = -1
        self._notes_generation = 0
        self._drop_dialog: Adw.MessageDialog | None = None
        self._stage_areas: list[Gtk.DrawingArea] = []
        self._plain_areas: list[Gtk.DrawingArea] = []
        self._strip_box: Gtk.Box | None = None
        self._strip_signature: tuple[object, ...] | None = None
        self._strip_refresh_pending = False
        self._toggles: dict[str, Gtk.ToggleButton] = {}
        self._flag_actions: dict[str, Gio.SimpleAction] = {}
        self._radio_actions: dict[str, Gio.SimpleAction] = {}
        self._syncing = False
        self._fitting = False
        self.scroller: Gtk.ScrolledWindow | None = None
        self.view: Gtk.TextView | None = None
        self.paned: Gtk.Paned | None = None
        self._settings: SettingsWindow | None = None
        self._drawbar: DrawBar | None = None
        self._draw_before = False  # whether mouse drawing was on before the drawing layout switched it on
        self._sketch_prev = layouts.AUTO  # the layout mode the drawing layout returns to

    # ---- construction ----
    def _build(self, options: Options) -> None:
        css.install()
        self.buffer = Gtk.TextBuffer()
        for name, props in TAGS.items():
            self.buffer.create_tag(name, **props)
        for name, scale in HEADING_SCALE.items():
            self.buffer.create_tag(name, scale=scale, weight=Pango.Weight.BOLD)
        self.main_holder = Gtk.Box(vexpand=True)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self.main_holder, "main")
        self.stack.add_named(self._build_overview(), "overview")
        self._install_actions()
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self._build_banners())
        content.append(self._build_search())  # a panel above the slides: searching never hides them
        content.append(self.stack)
        self.toasts = Adw.ToastOverlay(child=content)
        toolbar = Adw.ToolbarView(content=self.toasts)
        toolbar.add_top_bar(self._build_header(options.header))
        self.menubar = Gtk.PopoverMenuBar.new_from_model(self._menu_model(bar=True))
        self.menubar.set_visible(options.menubar)  # Alt shows and hides it
        toolbar.add_top_bar(self.menubar)
        toolbar.add_bottom_bar(self._build_footer())
        self._apply_status_visibility()
        self.set_content(toolbar)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._drop_files)
        self.add_controller(drop)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        keys.connect("key-released", self._on_key_released)
        self.add_controller(keys)
        for prop in ("default-width", "fullscreened", "maximized"):
            self.connect(f"notify::{prop}", self._on_resized)
        self._apply_layout(force=True)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: GLib.timeout_add(250, self._recompile_math))

    def destroy(self) -> None:
        """Destroy the window; callbacks queued for it become no-ops."""
        self._on_destroy()
        super().destroy()

    def _on_destroy(self, *_args: object) -> None:
        self._alive = False
        if GLib.MainContext.default().find_source_by_id(self._tick_source) is not None:
            GLib.source_remove(self._tick_source)  # no ticks for a gone window

    def _on_resized(self, *_args: object) -> None:
        """Window size changed: after it settles, pick the layout and realign what depends on the width."""
        if not self._resize_pending:
            self._resize_pending = True
            GLib.timeout_add(RESIZE_DEBOUNCE_MS, self._after_resize)

    def _after_resize(self) -> bool:
        self._resize_pending = False
        if not self._alive:
            return False
        self._apply_layout()
        self._fit_pane()
        self._refresh_strip()
        if self.scroller is not None:
            self._after_layout(self.scroller.get_vadjustment().get_value())
        return False

    # ---- state you can see: banners, toasts, tool summary ----
    def _build_banners(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for name, style_class, _title, button, command in BANNERS:
            banner = Adw.Banner(button_label=tr(button), revealed=False)
            banner.add_css_class(style_class)
            banner.connect("button-clicked", lambda _b, cmd=command: self.execute(cmd))
            self._banners[name] = banner
            box.append(banner)
        return box

    def _sync_banners(self) -> None:
        for name, _css, title, _button, _cmd in BANNERS:
            banner = self._banners[name]
            banner.set_title(tr(title).format(page=self.deck.page + 1))
            banner.set_revealed(self._flag(name))

    def _color_name(self, color: str) -> str:
        return next((name for name, value in COLORS.items() if value == color), color)

    def _tool_summary(self) -> str:
        if "ink" not in self.projector.caps:
            return ""
        tool, deck = self.ink.tool, self.deck
        kind = tr("highlighter") if tool.highlighter else tr("pen")
        parts = [f"{kind} {tr(self._color_name(tool.color))} {int(tool.width)}"]
        for text, on in (
            (tr("eraser"), tool.eraser),
            (tr("mouse draws"), tool.mouse_draw),
            (tr("laser"), deck.laser_on),
        ):
            if on:
                parts.append(text)
        if deck.board:
            parts.append(tr("board: {style}").format(style=tr(deck.board_style)))
        return ", ".join(parts)

    def _set_status(self, message: str, *, undo: bool = False) -> None:
        """Show a message as a toast (``undo`` adds an Undo button that restores erased ink)."""
        self.last_message = message
        if not message:
            return
        if self._toast is not None:
            self._toast.dismiss()
        toast = Adw.Toast(title=message, timeout=TOAST_S)
        if undo:
            toast.set_button_label(tr("Undo"))
            toast.set_action_name("win.restore-all")
        self._toast = toast
        self.toasts.add_toast(toast)

    # ---- header bar (configurable) ----
    def _icon_name(self, candidates: tuple[str, ...]) -> str | None:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        return next((name for name in candidates if theme.has_icon(name)), None)

    def item_button(self, name: str) -> Gtk.Button:
        """A flat button (or toggle) for a header item; it only runs the item's command and shows its state."""
        item = header_items.ITEMS[name]
        icon = self._icon_name(item.icons)
        kwargs = {"icon_name": icon} if icon else {"label": item.label}
        if item.toggle:
            button: Gtk.Button = Gtk.ToggleButton(tooltip_text=tr(item.tip), css_classes=["flat"], **kwargs)
            button.connect("toggled", lambda b, n=name: self._toggled(n, b.get_active()))
            self._toggles[name] = button
        else:
            button = Gtk.Button(tooltip_text=tr(item.tip), css_classes=["flat"], **kwargs)
            button.connect("clicked", lambda _b, cmd=item.command: self.execute(cmd))
        cap = COMMAND_CAPS.get(item.command)
        if cap is not None and cap not in self.projector.caps:
            button.set_sensitive(False)
            button.set_tooltip_text(tr("{tip} - not supported by this projector").format(tip=tr(item.tip)))
        return button

    def _toggled(self, name: str, active: bool) -> None:
        if not self._syncing:
            self.execute(f"{header_items.ITEMS[name].command} {'on' if active else 'off'}")

    def _header_widget(self, name: str) -> Gtk.Widget:
        if name == "goto":
            self.goto_entry = Gtk.Entry(
                width_chars=3, max_width_chars=3, placeholder_text="#", tooltip_text=tr("go to slide number")
            )
            self.goto_entry.connect("activate", self._goto_entry)
            return self.goto_entry
        if name == "menu":
            return Gtk.MenuButton(
                icon_name="open-menu-symbolic", menu_model=self._menu_model(), tooltip_text=tr("Menu"), primary=True
            )
        return self.item_button(name)

    def _title_widget(self, kind: str) -> Gtk.Widget | None:
        self.timer_icon = Gtk.Image(icon_name="media-playback-start-symbolic")
        self.timer_label = Gtk.Label(label="0:00", css_classes=["monospace"])
        box = Gtk.Box(spacing=6)
        box.append(self.timer_icon)
        box.append(self.timer_label)
        self.timer_button = Gtk.Button(
            child=box,
            css_classes=["flat", css.TIMER_CLASS],
            tooltip_text=tr("elapsed / time left; click to start or pause (t)"),
        )
        self.timer_button.connect("clicked", lambda _b: self.execute("timer"))
        self.title_pos = Gtk.Label(css_classes=["monospace"], tooltip_text=tr("viewed slide / total"))
        return {"timer": self.timer_button, "slide": self.title_pos}.get(kind)

    def _build_header(self, cfg: Header) -> Gtk.HeaderBar:
        bar = Gtk.HeaderBar()
        for name in cfg.start:
            bar.pack_start(self._header_widget(name))
        title = self._title_widget(cfg.title)
        if title is not None:
            bar.set_title_widget(title)
        for name in reversed(cfg.end):  # pack_end stacks from the right edge inwards
            bar.pack_end(self._header_widget(name))
        return bar

    # ---- menu model and actions (GTK 4 style: Gio.Menu + Gio.SimpleAction) ----
    def _flag(self, name: str) -> bool:
        deck, tool = self.deck, self.ink.tool
        return {
            "freeze": deck.frozen, "blackout": deck.blackout, "board": deck.board, "laser": deck.laser_on,
            "draw": tool.mouse_draw, "eraser": tool.eraser, "highlighter": tool.highlighter,
            "projector-fullscreen": self.projector.is_fullscreen(), "fullscreen": self.is_fullscreen(),
            "vim": self.vim_on, "show-slide": self.show_slide_on, "sketch": self.layout_active == layouts.DRAW,
            "menubar": self.menubar.get_visible(), "zoom": self.deck.zoom > 1.0, "slide-times": self.slide_times_on,
        }[name]  # fmt: skip

    def _radio_value(self, name: str) -> str:
        tool, laser = self.ink.tool, self.stage.laser
        return {
            "layout": self.layout_mode, "upcoming": str(self.upcoming), "target": str(self.timer.target_min),
            "color": self._color_name(tool.color), "width": str(int(tool.width)), "smooth": str(tool.smoothing),
            "shape": tool.shape,
            "eraser-size": str(round(tool.eraser_radius)), "board-style": self.deck.board_style,
            "laser-color": self._color_name(laser.color), "laser-size": str(round(laser.size)),
            "laser-style": laser.style,
        }[name]  # fmt: skip

    def _install_actions(self) -> None:
        plain = (
            "timer", "timer-reset", "undo", "redo", "clear", "clear-all", "restore-all", "export",
            "overview", "search", "prev", "next", "help", "settings", "edit", "open", "export-ink", "quit",
        )  # fmt: skip
        flags = (
            "freeze", "blackout", "board", "laser", "draw", "eraser", "highlighter",
            "projector-fullscreen", "fullscreen", "vim", "show-slide", "sketch", "menubar", "zoom", "slide-times",
        )  # fmt: skip
        for name in plain:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, cmd=name: self.execute(cmd))
            self.add_action(action)
        for name, prefill in (("goto-prompt", ":goto "), ("target-prompt", ":target ")):
            prompt = Gio.SimpleAction.new(name, None)
            prompt.connect("activate", lambda _a, _p, text=prefill: self._open_command(text))
            self.add_action(prompt)
        for name in flags:
            action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant.new_boolean(False))
            action.connect("activate", lambda _a, _p, n=name: self.execute(f"{n} {'off' if self._flag(n) else 'on'}"))
            self.add_action(action)
            self._flag_actions[name] = action
        for name in RADIO_MENUS:
            action = Gio.SimpleAction.new_stateful(
                name, GLib.VariantType.new("s"), GLib.Variant.new_string(self._radio_value(name))
            )
            action.connect("activate", lambda _a, p, n=name: self.execute(f"{n} {p.get_string()}"))
            self.add_action(action)
            self._radio_actions[name] = action
        for name, cap in COMMAND_CAPS.items():
            action = self.lookup_action(name)
            if action is not None and cap not in self.projector.caps:
                action.set_enabled(False)  # greyed out in the menu: this projector cannot do it

    def _sync_actions(self) -> None:
        """Bring menu marks, header toggles, banners and the tool summary in line with the real state."""
        self._syncing = True
        try:
            for name, action in self._flag_actions.items():
                action.set_state(GLib.Variant.new_boolean(self._flag(name)))
            for name, action in self._radio_actions.items():
                action.set_state(GLib.Variant.new_string(self._radio_value(name)))
            for name, button in self._toggles.items():
                active = self._flag(header_items.ITEMS[name].command)
                if button.get_active() != active:
                    button.set_active(active)
                (button.add_css_class if active else button.remove_css_class)(TOGGLE_CSS[name])
        finally:
            self._syncing = False
        self._sync_banners()
        self.tools_label.set_label(self._tool_summary())
        if self._drawbar is not None:
            self._drawbar.sync()
        if self._settings is not None:
            self._settings.sync()

    @staticmethod
    def _menu_item(label: str, action: str, accel: str = "") -> Gio.MenuItem:
        item = Gio.MenuItem.new(label, f"win.{action}")
        if accel:
            item.set_attribute_value("accel", GLib.Variant.new_string(accel))  # display only: shown as a key hint
        return item

    def _menu_model(self, *, bar: bool = False) -> Gio.Menu:
        """The main menu: everyday actions inline, the rest grouped in submenus. ``bar`` gives the classic menu bar."""
        timer, drawing, laser, view = self._tool_menus()
        if bar:
            return self._menubar_from(timer, drawing, laser, view)
        return self._popup_from(timer, drawing, laser, view)

    def _tool_menus(self) -> tuple[Gio.Menu, Gio.Menu, Gio.Menu, Gio.Menu]:
        """The Timer, Drawing, Laser pointer and View submenus, shared by the popup menu and the menu bar."""
        item = self._menu_item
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
        laser.append_section(
            None, _menu_section(item(tr("Laser pointer"), "laser", "p"), item(tr("Zoom"), "zoom", "x"))
        )
        _menu_inline(laser, "laser-color", "laser-size", "laser-style")

        view.append_section(None, _menu_section(
            _menu_radios("layout"), _menu_radios("upcoming"), item(tr("Console fullscreen"), "fullscreen", "<Shift>f"),
        ))  # fmt: skip
        view.append_section(None, _menu_section(
            item(tr("Vim keys"), "vim"), item(tr("Show slide for note hits"), "show-slide"),
            item(tr("Menu bar"), "menubar"), item(tr("Time per slide in the overview"), "slide-times"),
        ))  # fmt: skip
        return timer, drawing, laser, view

    def _popup_from(self, timer: Gio.Menu, drawing: Gio.Menu, laser: Gio.Menu, view: Gio.Menu) -> Gio.Menu:
        item = self._menu_item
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

    def _menubar_from(self, timer: Gio.Menu, drawing: Gio.Menu, laser: Gio.Menu, view: Gio.Menu) -> Gio.Menu:
        """File, Go, Audience, Tools, View and Help, built from the same items as the popup menu."""
        item = self._menu_item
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

    def _build_footer(self) -> Gtk.Box:
        self.cmd = Gtk.Entry(visible=False, placeholder_text=tr(":command  (Tab, :help)"), width_chars=22)
        self.cmd.connect("activate", self._run_command)
        cmd_keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        cmd_keys.connect("key-pressed", self._cmd_key)
        self.cmd.add_controller(cmd_keys)
        self.tools_label = Gtk.Label(
            xalign=0, hexpand=True, margin_start=8, ellipsize=Pango.EllipsizeMode.END,
            css_classes=["dim-label", "caption"], tooltip_text=tr("current pen, eraser, laser and board"),
        )  # fmt: skip
        self.info = Gtk.Label(
            margin_end=8,
            css_classes=["dim-label", "monospace"],
            tooltip_text=tr("schedule against the planned length, estimated finish time, clock"),
        )
        self.pos = Gtk.Label(
            margin_start=8, css_classes=["monospace"], tooltip_text=tr("viewed slide / total (projected slide)")
        )
        footer = Gtk.Box(margin_top=2, margin_bottom=2)
        for w in (self.pos, self.cmd, self.tools_label, self.info):
            footer.append(w)
        return footer

    # ---- previews and layouts ----
    def _page_area(self, get_page, height: int | None = None, *, staged: bool = True) -> Gtk.DrawingArea:
        """A preview. ``staged`` shows what the audience would see (board, ink, laser); else the plain slide."""
        area = Gtk.DrawingArea(hexpand=True, vexpand=height is None)
        if height:
            area.set_content_height(height)
        area.set_draw_func(lambda _a, cr, w, h: self._draw_page(cr, get_page(), w, h, staged))
        (self._stage_areas if staged else self._plain_areas).append(area)
        return area

    def _draw_page(self, cr, page: int, width: int, height: int, staged: bool = False) -> None:
        if not 0 <= page < self.doc.pages:
            return
        if staged:
            self.stage.draw(cr, page, width, height)
        else:
            self.doc.draw(cr, page, width, height)

    def _big_preview(self) -> Gtk.DrawingArea:
        """The large preview of the viewed page: draw on it with a pen, aim the laser with the pointer."""
        area = self._page_area(lambda: self.deck.view)
        if "ink" in self.projector.caps:  # a plain PDF viewer as projector cannot show ink
            InkInput(area, self.stage, self.ink, lambda: self.deck.view)
        LinkInput(area, self.stage, self.ink, lambda: self.deck.view, on_page=self.deck.goto, on_uri=self._open_uri)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self._laser_motion(area, x, y))
        motion.connect("leave", lambda _c: self.deck.set_laser(None))
        area.add_controller(motion)
        return area

    def _open_uri(self, uri: str) -> None:
        error = launch(uri)
        self._set_status(
            tr("link not opened: {error}").format(error=error) if error else tr("opened {uri}").format(uri=uri)
        )

    def _laser_motion(self, area: Gtk.DrawingArea, x: float, y: float) -> None:
        if self.deck.laser_on:
            self.deck.set_laser(self.stage.to_fraction(self.deck.view, area.get_width(), area.get_height(), x, y))

    def _captioned(self, caption: str, get_page, height: int, *, staged: bool) -> Gtk.Box:
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        column.append(Gtk.Label(label=caption, css_classes=["dim-label", "caption"]))
        column.append(self._page_area(get_page, height, staged=staged))
        return column

    def _notes_widget(self) -> Gtk.Widget:
        """The notes: the notes half of the PDF pages (if it has them) above the text notes."""
        if not self.doc.notes_side:
            return self._notes_text()
        pw, ph = self.doc.page_size(0)
        area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        area.set_draw_func(lambda _a, cr, w, h: self._draw_notes_page(cr, w, h))
        self._plain_areas.append(area)
        pages = Gtk.AspectFrame(ratio=pw / ph, obey_child=False, xalign=0.5, yalign=0.0, child=area)
        if self.notes is None:
            self.view = self.scroller = None
            return pages
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(pages)
        box.append(self._notes_text())
        return box

    def _draw_notes_page(self, cr, width: int, height: int) -> None:
        if 0 <= self.deck.view < self.doc.pages:
            self.doc.draw_notes(cr, self.deck.view, width, height)

    def _notes_text(self) -> Gtk.ScrolledWindow:
        """A scrolling view of the shared notes buffer; each layout gets its own view."""
        view = Gtk.TextView(
            buffer=self.buffer, editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=12, right_margin=12, vexpand=True,
        )  # fmt: skip
        scroller = Gtk.ScrolledWindow(child=view, min_content_width=NOTES_MIN_PX)
        scroller.get_vadjustment().connect("value-changed", lambda _a: self._mark_dirty())
        self.view, self.scroller = view, scroller
        return scroller

    def _paned(self, start: Gtk.Widget, end: Gtk.Widget, position: int) -> Gtk.Paned:
        paned = Gtk.Paned(
            start_child=start, end_child=end, position=position, resize_start_child=True, shrink_end_child=False
        )
        paned.connect("notify::position", lambda p, _s: self._remember_pane(p))
        self.paned = paned
        return paned

    def _remember_pane(self, paned: Gtk.Paned) -> None:
        if not self._fitting:  # only a user drag counts as a chosen split
            self._pane[self.layout_active] = paned.get_position()
            self._mark_dirty()

    def _small_row(self, height: int) -> Gtk.Box | None:
        """The audience and next previews side by side, or None when both are hidden."""
        row = Gtk.Box(spacing=6, homogeneous=True)
        if "audience" not in self.hidden:
            row.append(self._captioned(tr("audience"), lambda: self.deck.page, height, staged=True))
        if "next" not in self.hidden:
            row.append(self._captioned(tr("next"), lambda: self.deck.view + 1, height, staged=False))
        return row if row.get_first_child() is not None else None

    def _notes_or_none(self) -> Gtk.Widget | None:
        if "notes" in self.hidden:
            self.view = self.scroller = None
            return None
        return self._notes_widget()

    def _build_compact(self) -> Gtk.Widget:
        """Notebook layout: big preview with audience and next below it, notes on the right."""
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        left.append(self._big_preview())
        self._append_palette(left)
        small = self._small_row(SMALL_H)
        if small is not None:
            left.append(small)
        notes = self._notes_or_none()
        if notes is None:
            return left
        return self._paned(left, notes, self._pane.get(layouts.COMPACT, 460))

    def _build_wide(self) -> Gtk.Widget:
        """Big-screen layout: large slide, a bigger next slide and tall notes, and a filmstrip underneath."""
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        row = self._small_row(WIDE_ROW_H)
        if row is not None:
            right.append(row)
        notes = self._notes_or_none()
        if notes is not None:
            right.append(notes)
        if right.get_first_child() is None:
            top: Gtk.Widget = self._big_preview()
        else:
            width = self.get_width() or self.get_default_size()[0]
            top = self._paned(self._big_preview(), right, self._pane.get(layouts.WIDE, int(width * 0.58)))
        top.set_vexpand(True)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        column.append(top)
        self._append_palette(column)
        if "strip" not in self.hidden:
            self._strip_box = Gtk.Box(
                spacing=layouts.STRIP_GAP_PX, margin_start=layouts.STRIP_GAP_PX, margin_top=4, margin_bottom=4
            )
            column.append(Gtk.ScrolledWindow(child=self._strip_box, vscrollbar_policy=Gtk.PolicyType.NEVER))
        return column

    @staticmethod
    def _scrolled_bar(bar: Gtk.Widget) -> Gtk.ScrolledWindow:
        """A toolbar that scrolls sideways instead of forcing the window wide."""
        return Gtk.ScrolledWindow(
            child=bar, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vscrollbar_policy=Gtk.PolicyType.NEVER
        )

    def _append_palette(self, column: Gtk.Box) -> None:
        """The pen palette under the slide, unless the user hid that panel."""
        if "palette" not in self.hidden:
            self._drawbar = DrawBar(self, self.palette)
            column.append(self._scrolled_bar(self._drawbar))

    def _build_draw(self) -> Gtk.Widget:
        """Quick drawing: the slide as large as the window allows, with the drawing toolbar underneath."""
        self.view = self.scroller = None
        self._drawbar = DrawBar(self, self.palette)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        column.append(self._big_preview())
        column.append(self._scrolled_bar(self._drawbar))
        return column

    @property
    def menubar_on(self) -> bool:
        """Whether the menu bar is shown (a settings row reads it)."""
        return self.menubar.get_visible()

    @property
    def zoom_factor(self) -> float:
        """What a plain ``zoom`` magnifies by."""
        return self.tools.zoom_factor

    def pen_color_name(self) -> str:
        """Name of the current pen colour (empty for a custom one)."""
        return self._color_name(self.ink.tool.color)

    def pen_shape(self) -> str:
        """Current drag shape."""
        return self.ink.tool.shape

    def pen_width(self) -> float:
        """Current pen width."""
        return self.ink.tool.width

    def target_minutes(self) -> int:
        """The planned lecture length."""
        return self.timer.target_min

    def _apply_layout(self, *, force: bool = False) -> None:
        """Show the layout the mode and window width call for, rebuilding the main page only when it changes."""
        width = self.get_width() or self.get_default_size()[0]
        active = layouts.resolve(self.layout_mode, width, self.layout_active)
        if not force and active == self.layout_active:
            return
        keep = self.scroller.get_vadjustment().get_value() if self.scroller is not None else 0.0
        self._switch_drawing_mouse(self.layout_active, active)
        self.layout_active = active
        self._stage_areas.clear()
        self._plain_areas.clear()
        self._strip_box = self.paned = self._drawbar = None
        self._strip_signature = None
        child = self.main_holder.get_first_child()
        if child is not None:
            self.main_holder.remove(child)
        builders = {layouts.WIDE: self._build_wide, layouts.DRAW: self._build_draw}
        self.main_holder.append(builders.get(active, self._build_compact)())
        GLib.idle_add(self._after_layout, keep)
        self._refresh_strip()
        self._mark_current_section()
        self._sync_actions()

    def _switch_drawing_mouse(self, before: str, after: str) -> None:
        """The drawing layout lets the mouse draw; leaving it puts the earlier setting back."""
        tool = self.ink.tool
        if after == layouts.DRAW and before != layouts.DRAW:
            self._draw_before, tool.mouse_draw = tool.mouse_draw, True
        elif before == layouts.DRAW and after != layouts.DRAW:
            tool.mouse_draw = self._draw_before
        else:
            return
        self.ink.notify()

    def _after_layout(self, keep: float) -> bool:
        """After a rebuild, line wrapping differs: realign to the current slide's notes, else restore the offset."""
        if self._alive and self.scroller is not None:
            current = self._current_section()
            if current is not None:
                self._scroll_to_section(current)
            else:
                self.scroller.get_vadjustment().set_value(keep)
        return False

    def _fit_pane(self) -> None:
        """Until the user drags the splitter, the wide layout gives the slide 58% of the window width."""
        if self.layout_active != layouts.WIDE or layouts.WIDE in self._pane or self.paned is None:
            return
        want = round(self.get_width() * WIDE_SLIDE_SHARE)
        if want > 0 and abs(self.paned.get_position() - want) > PANE_TOLERANCE_PX:
            self._fitting = True
            self.paned.set_position(want)
            self._fitting = False

    def _refresh_strip(self) -> None:
        """Rebuild the filmstrip: ``previous`` slides, the viewed one, and ``upcoming`` ones."""
        box = self._strip_box
        if box is None:
            return
        pages = layouts.strip_pages(self.deck.view, self.deck.pages, self.previous, self.upcoming)
        tw = layouts.thumb_width(max(self.get_width(), 400), len(pages))
        pw, ph = self.doc.page_size(0)
        th = max(40, round(tw * ph / pw))
        signature = (tuple(pages), tw, th, self.deck.view, self.deck.page, self.doc.version)
        # Removing a crossing-event target while handling pointer motion can crash GTK.
        if signature == self._strip_signature:
            return
        self._strip_signature = signature
        child = box.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            box.remove(child)
            child = following
        for page in pages:
            box.append(self._strip_thumb(page, tw, th))

    def _queue_strip_refresh(self) -> None:
        if not self._strip_refresh_pending:
            self._strip_refresh_pending = True
            GLib.idle_add(self._idle_refresh_strip)

    def _idle_refresh_strip(self) -> bool:
        self._strip_refresh_pending = False
        if self._alive:
            self._refresh_strip()
        return False

    def _strip_thumb(self, page: int, width: int, height: int) -> Gtk.DrawingArea:
        area = Gtk.DrawingArea(
            content_width=width, content_height=height, tooltip_text=tr("slide {n}").format(n=page + 1)
        )
        area.set_draw_func(lambda _a, cr, w, h: self._draw_thumb(cr, page, w, h))
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self.execute(f"goto {page + 1}"))
        area.add_controller(click)
        return area

    def _draw_thumb(self, cr, page: int, width: int, height: int) -> None:
        cr.set_source_surface(self.doc.thumbnail(page, width, height), 0, 0)
        cr.paint()
        if page == self.deck.view:
            cr.set_source_rgb(*ACCENT_RGB)
            cr.set_line_width(4)
            cr.rectangle(2, 2, width - 4, height - 4)
            cr.stroke()
        if page == self.deck.page:  # what the audience sees right now
            cr.set_source_rgb(*LIVE_RGB)
            cr.arc(width - 10, 10, 5, 0, 6.2832)
            cr.fill()
        cr.select_font_face("sans")
        cr.set_font_size(11)
        cr.set_source_rgba(0, 0, 0, 0.6)
        cr.rectangle(0, height - 16, 26, 16)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.move_to(4, height - 4)
        cr.show_text(str(page + 1))

    def _build_overview(self) -> Gtk.ScrolledWindow:
        self.flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.SINGLE,
            activate_on_single_click=False,
            homogeneous=True,
            max_children_per_line=12,
            valign=Gtk.Align.START,
        )  # fmt: skip  (valign: tiles keep their own height instead of stretching to the window)
        self.flow.connect("child-activated", self._overview_pick)  # double click or Enter: go there and leave
        self.flow.connect("selected-children-changed", self._overview_preview)  # single click: look at it
        return Gtk.ScrolledWindow(child=self.flow)

    def _build_search(self) -> Gtk.Revealer:
        self.search_entry = Gtk.SearchEntry(placeholder_text=tr("Search slides and notes, Enter to run"), hexpand=True)
        self.search_entry.connect("activate", self._run_search)
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.results.connect("row-activated", lambda _l, row: self._pick_hit(row.get_index()))
        scroller = Gtk.ScrolledWindow(
            child=self.results, max_content_height=SEARCH_PANEL_H, propagate_natural_height=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )  # fmt: skip
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=6,
            margin_start=12,
            margin_end=12,
            margin_top=8,
            margin_bottom=8,
        )
        box.append(self.search_entry)
        box.append(scroller)
        self.search_revealer = Gtk.Revealer(child=box, transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        return self.search_revealer

    # ---- deck and timer ----
    def _on_deck(self) -> None:
        self.times.mark(time.time(), self.deck.page, self.timer.running)
        proj = f" (proj {self.deck.page + 1})" if self.deck.page != self.deck.view else ""
        self.pos.set_label(f"{self.deck.view + 1} / {self.deck.pages}{proj}")
        self.title_pos.set_label(f"{self.deck.view + 1} / {self.deck.pages}")
        for area in (*self._stage_areas, *self._plain_areas):
            area.queue_draw()
        self._queue_strip_refresh()
        self._sync_actions()
        self._mark_current_section()
        self._mark_dirty()

    def _on_ink(self) -> None:
        for area in self._stage_areas:
            area.queue_draw()
        self._sync_actions()

    def _mark_dirty(self) -> None:
        self.dirty = True

    def _goto_entry(self, entry: Gtk.Entry) -> None:
        text = entry.get_text().strip()
        if text.isdigit():
            self.deck.goto(int(text) - 1)
        entry.set_text("")
        self.set_focus(None)

    def _toggle_timer(self) -> None:
        now = time.time()
        self.timer.toggle(now)
        self.times.mark(now, self.deck.page, self.timer.running)
        self._mark_dirty()
        self._tick()

    def _reset_timer(self) -> None:
        self.timer.reset()
        self.times.clear()
        self._mark_dirty()
        self._tick()

    def _rebound(self, message: str) -> None:
        self._set_status(message)
        self._mark_dirty()

    def _cmd_palette(self, arg: str) -> None:
        """``palette red blue ...`` chooses the pen colours offered under the slide; ``palette default`` resets."""
        names = tuple(dict.fromkeys(arg.replace(",", " ").split()))
        if names == ("default",):
            names = self.options.drawing.palette
        if not names or any(n not in COLORS for n in names):
            self._set_status(tr("palette: one or more of {names}").format(names=" ".join(COLORS)))
            return
        self.palette = names
        self._apply_layout(force=True)  # the palette is part of the page
        self._sync_actions()
        self._mark_dirty()

    def _cmd_notes_names(self, arg: str) -> None:
        """``notes-names a.md b.tex`` sets the file names looked for beside the slides; ``none`` clears them."""
        if not arg.strip():
            self._set_status(tr("notes files: {names}").format(names=" ".join(self.notes_names) or tr("none")))
            return
        names = tuple(dict.fromkeys(arg.replace(",", " ").split()))
        if names == ("none",):
            names = ()
        if any(Path(n).name != n for n in names):
            self._set_status(tr("notes-names: file names, not paths"))
            return
        self.notes_names = names
        self._sync_actions()
        self._mark_dirty()
        self._set_status(tr("notes files: {names}").format(names=" ".join(names) or tr("none")))

    def _changed_preferences(self) -> dict[str, object]:
        """Preferences that differ from ``options.toml``; only those are remembered, so editing the file still works."""
        opt, changed = self.options, {}
        if self.vim.changed:
            changed["keys"] = dict(self.vim.changed)
        if self.palette != opt.drawing.palette:
            changed["palette"] = list(self.palette)
        if self.notes_names != opt.notes_names:
            changed["notes_names"] = list(self.notes_names)
        if self.slide_times_on != opt.slide_timers:
            changed["slide_times_on"] = self.slide_times_on
        if self.tools.zoom_factor != opt.zoom_factor:
            changed["zoom_factor"] = self.tools.zoom_factor
        return changed

    def _restore_preferences(self, saved: dict[str, object]) -> None:
        self.vim.restore(saved.get("keys"), self._commands)
        palette, names = saved.get("palette"), saved.get("notes_names")
        if isinstance(palette, list) and palette and all(i in COLORS for i in palette):
            self.palette = tuple(palette)
        if isinstance(names, list) and all(isinstance(i, str) and Path(i).name == i for i in names):
            self.notes_names = tuple(names)
        if isinstance(saved.get("slide_times_on"), bool):
            self.slide_times_on = bool(saved["slide_times_on"])
        factor = saved.get("zoom_factor")
        if isinstance(factor, int | float) and not isinstance(factor, bool):
            self.tools.set_zoom_factor(str(factor))

    def _cmd_slide_times(self, on: bool) -> None:
        self._set_pref("slide_times_on", on)
        self._refresh_thumb_times()

    def _refresh_thumb_times(self) -> None:
        """Put the time spent on each slide under its overview thumbnail (blank for slides never shown)."""
        for page, label in enumerate(self._thumb_labels):
            seconds = self.times.of(page)
            shown = self.slide_times_on and seconds >= 1
            label.set_label(f"{page + 1}  {format_seconds(seconds)}" if shown else str(page + 1))

    def _tick(self) -> bool:
        now = time.time()
        self.times.mark(now, self.deck.page, self.timer.running)
        if self.stack.get_visible_child_name() == "overview":
            self._refresh_thumb_times()
        self.timer_label.set_label(
            f"{format_seconds(self.timer.elapsed(now))} / {format_seconds(self.timer.left(now))}"
        )
        self.timer_icon.set_from_icon_name(
            "media-playback-pause-symbolic" if self.timer.running else "media-playback-start-symbolic"
        )
        (self.timer_label.add_css_class if self.timer.running else self.timer_label.remove_css_class)("accent")
        self._apply_layout()
        self._fit_pane()
        self.info.set_label(schedule_summary(self.timer, now, self.deck.view, self.deck.pages))
        return True

    # ---- fullscreen ----
    def _set_console_fullscreen(self, on: bool) -> None:
        if on:
            self.fullscreen()
        else:
            self.unfullscreen()

    # ---- pages: overview and search ----
    def _show(self, name: str) -> None:
        self.stack.set_visible_child_name(name)

    def show_main(self) -> None:
        """Back to the slides: close the command line, search and overview (a cancelled overview restores the view)."""
        self.cmd.set_visible(False)
        self.search_revealer.set_reveal_child(False)
        if self._overview_origin is not None:
            self.deck.peek(self._overview_origin)  # leaving the overview without choosing: previous condition
            self._overview_origin = None
        self._show("main")
        self.set_focus(None)

    def show_overview(self) -> None:
        """Thumbnails of all slides: a click looks at one, a double click goes there, Esc or the button cancels."""
        if self.stack.get_visible_child_name() == "overview":
            self.show_main()
            return
        self.search_revealer.set_reveal_child(False)
        if self._flow_pages() != self.doc.pages:
            self.flow.remove_all()
            self._thumb_labels = []
            for i in range(self.doc.pages):
                self.flow.append(self._thumbnail(i))
        self._refresh_thumb_times()
        self._overview_origin = self.deck.view
        current = self.flow.get_child_at_index(self.deck.view)
        if current is not None:
            self._overview_busy = True
            self.flow.select_child(current)
            self._overview_busy = False
        self._show("overview")

    def _overview_preview(self, flow: Gtk.FlowBox) -> None:
        selected = flow.get_selected_children()
        if selected and not self._overview_busy:
            self.deck.peek(selected[0].get_index())  # look only; the projector stays where it is

    def _overview_pick(self, _flow: Gtk.FlowBox, child: Gtk.FlowBoxChild) -> None:
        self._overview_origin = None  # a deliberate choice: do not restore
        self.deck.goto(child.get_index())
        self.show_main()

    def _flow_pages(self) -> int:
        count = 0
        while self.flow.get_child_at_index(count) is not None:
            count += 1
        return count

    def _thumbnail(self, page: int) -> Gtk.Overlay:
        area = Gtk.DrawingArea(content_width=THUMB_W, content_height=THUMB_H)
        area.set_draw_func(lambda _a, cr, w, h: self._draw_page(cr, page, w, h))  # drawn only when visible
        label = Gtk.Label(label=str(page + 1), halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
        self._thumb_labels.append(label)
        overlay = Gtk.Overlay(child=area)
        overlay.add_overlay(label)
        return overlay

    def show_search(self, *, toggle: bool = True) -> None:
        """Open the search panel above the slides (or close it again when ``toggle`` and it is open)."""
        if toggle and self.search_revealer.get_reveal_child():
            self.show_main()
            return
        self.search_revealer.set_reveal_child(True)
        self.search_entry.grab_focus()

    def _run_search(self, entry: Gtk.SearchEntry) -> None:
        self.hits = search.find(entry.get_text(), self.doc.texts(), [(s.slide, s.text) for s in self._sections])
        self.hit = -1
        self.results.remove_all()
        for h in self.hits:
            kind = tr("Slide {n}").format(n=h.slide)
            if h.kind != "slide":
                kind = tr("Notes (slide {n})").format(n=h.slide) if h.slide else tr("Notes")
            row = Adw.ActionRow(title=kind, subtitle=GLib.markup_escape_text(h.snippet), activatable=True)
            row.set_subtitle_lines(2)
            self.results.append(row)
        if not self.hits:
            self.results.append(Adw.ActionRow(title=tr("No matches"), activatable=False))

    def show_help(self) -> None:
        """A page listing every command with usage, key and description; picking one starts typing it."""
        unsupported = {name for name, cap in COMMAND_CAPS.items() if cap not in self.projector.caps}
        page = Adw.PreferencesPage()
        intro = tr("Open the command line with : (Tab completes), or pick a row to start typing it.")
        page.add(Adw.PreferencesGroup(title=tr("Commands"), description=intro))
        groups: dict[str, Adw.PreferencesGroup] = {}
        for group, usage, text, key in commands.help_entries(self._commands, self.vim.key_for):
            if group not in groups:
                groups[group] = Adw.PreferencesGroup(title=tr(group))
                page.add(groups[group])
            name = usage.split()[0]
            note = tr("  (not supported by this projector)") if name in unsupported else ""
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(usage),
                subtitle=GLib.markup_escape_text(tr(text) + note),
                activatable=True,
            )
            if key:
                row.add_suffix(Gtk.Label(label=key, css_classes=["dim-label", "monospace"]))
            row.connect("activated", lambda _r, n=name: self._help_pick(n))
            groups[group].add(row)
        old = self.stack.get_child_by_name("help")
        if old is not None:
            self.stack.remove(old)
        self.stack.add_named(page, "help")
        self._show("help")

    def _help_pick(self, name: str) -> None:
        self.show_main()
        self._open_command(f":{name} ")

    def _pick_hit(self, index: int) -> None:
        if index < len(self.hits):
            self.show_hit(index)  # the panel stays open so you can step through the other hits

    def show_hit(self, index: int) -> None:
        """Jump to a search hit: slide hits move the view, note hits scroll the notes."""
        if not self.hits:
            return
        self.hit = index % len(self.hits)
        h = self.hits[self.hit]
        self.buffer.remove_tag_by_name("hit", self.buffer.get_start_iter(), self.buffer.get_end_iter())
        if h.kind == "slide":
            self.deck.goto(h.index)
            return
        if h.slide and self.show_slide_on:
            self.deck.peek(h.slide - 1)  # preview only: the projector is not moved
        self._scroll_to_section(h.index)  # after peek, which scrolls to the slide's own section
        self.buffer.apply_tag_by_name("hit", *self._section_range(h.index))

    # ---- commands and keys ----
    def _build_commands(self) -> dict[str, Callable[[str], None]]:
        deck, c, t = self.deck, commands, self.tools
        table = {
            "next": lambda a: deck.step(c.count(a)),
            "prev": lambda a: deck.step(-c.count(a)),
            "goto": self._cmd_goto,
            "first": lambda _a: deck.goto(0),
            "last": lambda _a: deck.goto(deck.pages - 1),
            "scroll-down": lambda a: self._scroll(c.count(a)),
            "scroll-up": lambda a: self._scroll(-c.count(a)),
            "search": self._cmd_search,
            "hit-next": lambda _a: self.show_hit(self.hit + 1),
            "hit-prev": lambda _a: self.show_hit(self.hit - 1),
            "show-slide": lambda a: self._set_pref("show_slide_on", c.flag(a, self.show_slide_on)),
            "overview": lambda _a: self.show_overview(),
            "main": lambda _a: self.show_main(),
            "freeze": lambda a: deck.set_frozen(c.flag(a, deck.frozen)),
            "blackout": lambda a: self._cmd_blackout(c.flag(a, deck.blackout)),
            "timer": lambda _a: self._toggle_timer(),
            "timer-reset": lambda _a: self._reset_timer(),
            "target": self._cmd_target,
            "fullscreen": lambda a: self._set_console_fullscreen(c.flag(a, self.is_fullscreen())),
            "projector-fullscreen": lambda a: self.projector.fullscreen(c.flag(a, self.projector.is_fullscreen())),
            "vim": lambda a: self._set_pref("vim_on", c.flag(a, self.vim_on)),
            "layout": self._cmd_layout,
            "upcoming": lambda a: self._cmd_count("upcoming", a, layouts.MAX_UPCOMING),
            "previous": lambda a: self._cmd_count("previous", a, layouts.MAX_PREVIOUS),
            "clear": lambda _a: self.ink.clear(self._view_layer()),
            "undo": lambda _a: self.ink.undo(self._view_layer()),
            "redo": lambda _a: self.ink.redo(self._view_layer()),
            "clear-all": lambda _a: self._cmd_clear_all(),
            "restore-all": lambda _a: self._tool(t.restore_all),
            "draw": lambda a: self._set_tool("mouse_draw", c.flag(a, self.ink.tool.mouse_draw)),
            "eraser": lambda a: self._tool(t.eraser, c.flag(a, self.ink.tool.eraser)),
            "highlighter": lambda a: self._tool(t.highlighter, c.flag(a, self.ink.tool.highlighter)),
            "color": lambda a: self._tool(t.color, a),
            "width": lambda a: self._tool(t.width, a),
            "smooth": lambda a: self._tool(t.smoothing, a),
            "shape": lambda a: self._tool(t.shape, a),
            "eraser-size": lambda a: self._tool(t.eraser_size, a),
            "highlight-alpha": lambda a: self._tool(t.highlight_alpha, a),
            "board": lambda a: self._cmd_board(c.flag(a, deck.board)),
            "board-style": lambda a: self._tool(t.board_style, a),
            "laser": lambda a: deck.set_laser_on(c.flag(a, deck.laser_on)),
            "zoom": lambda a: self._tool(t.zoom, a),
            "zoom-factor": lambda a: self._tool(t.set_zoom_factor, a),
            "slide-times": lambda a: self._cmd_slide_times(c.flag(a, self.slide_times_on)),
            "bind": lambda a: self._rebound(self.vim.rebind(a, self._commands)),
            "unbind": lambda a: self._rebound(self.vim.unbind(a, self._commands)),
            "palette": self._cmd_palette,
            "notes-names": self._cmd_notes_names,
            "laser-color": lambda a: self._tool(t.laser_color, a),
            "laser-size": lambda a: self._tool(t.laser_size, a),
            "laser-style": lambda a: self._tool(t.laser_style, a),
            "export": self._cmd_export,
            "export-ink": self._cmd_export_ink,
            "panel": self._cmd_panel,
            "settings": lambda _a: self._cmd_settings(),
            "edit": lambda _a: self._cmd_edit(),
            "open": lambda _a: self._cmd_open(),
            "menubar": lambda a: self._cmd_menubar(c.flag(a, self.menubar.get_visible())),
            "sketch": lambda a: self._cmd_sketch(c.flag(a, self.layout_active == layouts.DRAW)),
            "help": self._cmd_help,
            "quit": lambda _a: self.close(),
        }
        return apply_caps(table, self.projector.caps, self._set_status)

    def execute(self, line: str) -> None:
        """Run one command line, the single path used by buttons, keys and the ``:`` entry."""
        name, arg = commands.parse(line)
        handler = self._commands.get(name)
        if handler is None:
            self._set_status(tr("unknown command: {name} (:help lists them)").format(name=name))
            return
        self._set_status("")
        handler(arg)

    def _set_pref(self, name: str, value: bool) -> None:
        setattr(self, name, value)
        self._sync_actions()
        self._mark_dirty()

    def _cmd_layout(self, arg: str) -> None:
        mode = arg or layouts.AUTO
        if mode == "toggle":
            mode = layouts.COMPACT if self.layout_active == layouts.WIDE else layouts.WIDE
        if mode not in layouts.MODES:
            self._set_status(tr("layout: auto, compact, wide, draw or toggle"))
            return
        if mode == layouts.DRAW and self.layout_mode != layouts.DRAW:
            self._sketch_prev = self.layout_mode  # what leaving the drawing layout returns to
        self.layout_mode = mode
        self._apply_layout()
        self._sync_actions()
        self._mark_dirty()

    def _cmd_menubar(self, on: bool) -> None:
        self.menubar.set_visible(on)
        self._sync_actions()

    def _cmd_sketch(self, on: bool) -> None:
        if on != (self.layout_active == layouts.DRAW):
            self._cmd_layout(layouts.DRAW if on else self._sketch_prev)

    def _cmd_panel(self, arg: str) -> None:
        name, _, value = arg.partition(" ")
        if name not in layouts.PANELS:
            self._set_status(tr("panel needs one of: {names}").format(names=" ".join(layouts.PANELS)))
            return
        show = commands.flag(value.strip(), name not in self.hidden)
        (self.hidden.discard if show else self.hidden.add)(name)
        if show and self.layout_active == layouts.DRAW and name not in ("status", "palette"):
            self._cmd_layout(self._sketch_prev)  # the drawing layout has no panels: showing one leaves it
        self._apply_status_visibility()
        self._apply_layout(force=True)
        self._sync_actions()
        self._mark_dirty()

    def _apply_status_visibility(self) -> None:
        for widget in (self.pos, self.tools_label, self.info):
            widget.set_visible("status" not in self.hidden)

    def _cmd_settings(self) -> None:
        if self._settings is None:
            self._settings = SettingsWindow(self, self)
            self._settings.connect("close-request", self._settings_closed)
        self._settings.present()

    def _settings_closed(self, _window: Gtk.Window) -> bool:
        self._settings = None
        return False

    def _cmd_edit(self) -> None:
        if self.notes is None:
            self._set_status(tr("no notes are loaded: start lectos with a notes file or use Open"))
            return
        slide = self.deck.view + 1
        index = self._current_section()
        text = self._sections[index].text if index is not None else ""
        NotesEditor(self, slide, text, lambda edited: self._save_notes(slide, edited)).present()

    def _save_notes(self, slide: int, text: str) -> None:
        if self.notes is None:
            return
        try:
            self.notes.save(slide, text)
        except NotesError as exc:
            self._set_status(str(exc))
            return
        self._notes_mtime = -1  # reload now
        self.poll_notes()
        self._set_status(tr("notes of slide {n} saved").format(n=slide))

    def _cmd_open(self) -> None:
        start.choose_files(self, self.doc.path.parent, self._open_files)

    def _drop_files(self, _target: Gtk.DropTarget, value: object, _x: float, _y: float) -> bool:
        return self._open_files(start.dropped_paths(value))

    def _open_files(self, paths: list[Path]) -> bool:
        if len(paths) == 1 and paths[0].is_dir():
            found = discover(paths[0], self.notes_names)
            if not found:
                self._set_status(tr("no PDF in {folder}").format(folder=paths[0]))
                return False
            paths = [found[0]]
        pdf, notes = start.selection(paths)
        if pdf:
            self._confirm_drop(pdf, slides=True, notes=notes)
        elif notes:
            self._confirm_drop(notes, slides=False)
        else:
            self._set_status(tr("Choose one PDF, one notes file, or both."))
            return False
        return True

    def _confirm_drop(self, path: Path, *, slides: bool, notes: Path | None = None) -> None:
        if self._drop_dialog is not None:
            return
        current = self.doc.path.name if slides else self._notes_name()
        heading = tr("Replace slides?") if slides else tr("Replace notes?")
        name = tr("{pdf} and {notes}").format(pdf=path.name, notes=notes.name) if notes else path.name
        body = (
            tr("Replace {old} with {new}?").format(old=current, new=name)
            if current
            else tr("Use {new} as the notes?").format(new=path.name)
        )
        # MessageDialog supports the project's libadwaita 1.4 minimum.
        dialog = Adw.MessageDialog.new(self, heading, body)
        dialog.set_modal(True)
        dialog.add_response("cancel", tr("Cancel"))
        dialog.add_response("replace", tr("Replace"))
        dialog.set_response_appearance("replace", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._drop_response, path, slides, notes)
        self._drop_dialog = dialog
        dialog.present()

    def notes_file(self) -> Path | None:
        """The current notes file (None for none, or notes that are not a file, like PDF annotations)."""
        return getattr(self.notes, "path", None) or getattr(self.notes, "tex", None)

    def _notes_name(self) -> str:
        path = self.notes_file()
        return path.name if path is not None else ""

    def _drop_response(
        self, dialog: Adw.MessageDialog, response: str, path: Path, slides: bool, notes: Path | None
    ) -> None:
        if self._drop_dialog is dialog:
            self._drop_dialog = None
        dialog.close()
        if response != "replace":
            return
        if slides:
            if self.on_replace_slides is None:
                self._set_status(tr("opening other slides is not available here"))
                return
            self.on_replace_slides(path, notes)
            return
        self._replace_notes(path)

    def _replace_notes(self, path: Path) -> None:
        source = open_notes(path, self.doc.path)
        try:
            stamp, sections = source.stamp(), source.load()
        except NotesError as exc:
            self._set_status(str(exc))
            return
        except OSError as exc:
            self._set_status(tr("cannot read {path}: {error}").format(path=path, error=exc))
            return
        if not any(s.slide is not None and 1 <= s.slide <= self.doc.pages for s in sections):
            self._set_status(tr("No notes for this presentation in {name}").format(name=path.name))
            return
        self.notes = source
        self._install_notes(sections, stamp)
        if self.search_entry.get_text():
            self._run_search(self.search_entry)
        else:
            self.hits = []
            self.hit = -1
            self.results.remove_all()
        self._set_status(tr("notes replaced with {name}").format(name=path.name))

    def _cmd_count(self, name: str, arg: str, maximum: int) -> None:
        if not arg.isdigit():
            self._set_status(tr("{name} needs a number 0..{maximum}").format(name=name, maximum=maximum))
            return
        setattr(self, name, layouts.clamp_count(int(arg), maximum))
        self._queue_strip_refresh()
        self._sync_actions()
        self._mark_dirty()

    def _cmd_goto(self, arg: str) -> None:
        if arg.isdigit():
            self.deck.goto(int(arg) - 1)
        else:
            self._set_status(tr("goto needs a slide number"))

    def _cmd_target(self, arg: str) -> None:
        minutes = parse_minutes(arg)
        if minutes is None:
            self._set_status(tr("target needs a length like 90, 1h30, 1:30 or 45m (at most 24 h)"))
            return
        self.timer.target_min = minutes
        self._sync_actions()
        self._mark_dirty()

    def _view_layer(self) -> str:
        return self.stage.layer(self.deck.view)

    def _set_tool(self, name: str, value: bool) -> None:
        setattr(self.ink.tool, name, value)
        self.ink.notify()
        off, on = TOOL_FLAG_MESSAGES[name]
        self._set_status(tr(on if value else off))

    def _tool(self, action: Callable[..., str], *args: object) -> None:
        """Run a pen/board/laser setting from ``Tools`` and show what it did."""
        self._set_status(action(*args))
        self._sync_actions()

    def _cmd_clear_all(self) -> None:
        message = self.tools.clear_all()
        self._set_status(message, undo=bool(self.ink.last_cleared))
        self._sync_actions()

    def _cmd_export(self, arg: str) -> None:
        base = Path(arg).expanduser() if arg else self.doc.path.with_name(f"{self.doc.path.stem}-annotated.pdf")
        target = unique(base)  # never overwrite an existing file
        try:
            pages = self.stage.export_pdf(target)
        except (OSError, cairo.Error) as exc:
            self._set_status(tr("export failed: {error}").format(error=exc))
            return
        self._set_status(tr("wrote {path} ({pages} pages)").format(path=target, pages=pages))

    def _cmd_export_ink(self, arg: str) -> None:
        page = self.deck.view
        name = "board" if self.deck.board else f"slide-{page + 1}"
        base = Path(arg).expanduser() if arg else self.doc.path.with_name(f"{self.doc.path.stem}-{name}-ink.png")
        target = unique(base)
        try:
            self.stage.export_ink_png(target, page)
        except (OSError, cairo.Error) as exc:
            self._set_status(tr("export failed: {error}").format(error=exc))
            return
        self._set_status(tr("wrote {path}").format(path=target))

    def _cmd_help(self, arg: str) -> None:
        if arg:
            self._set_status(commands.describe(arg, self.vim.key_for))
        else:
            self.show_help()

    def _cmd_board(self, on: bool) -> None:
        if on != self.deck.board:
            self.deck.toggle_board()

    def _cmd_blackout(self, on: bool) -> None:
        if on != self.deck.blackout:
            self.deck.toggle_blackout()

    def _cmd_search(self, arg: str) -> None:
        self.show_search(toggle=not arg)
        if arg:
            self.search_entry.set_text(arg)
            self._run_search(self.search_entry)

    def _run_command(self, entry: Gtk.Entry) -> None:
        line = entry.get_text()
        self.show_main()
        self.execute(line)

    def _cmd_key(self, _c: Gtk.EventControllerKey, keyval: int, _code: int, _state: Gdk.ModifierType) -> bool:
        if keyval not in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            return False
        line, matches = commands.complete(self.cmd.get_text(), self._commands)
        self.cmd.set_text(line)
        self.cmd.set_position(-1)
        self._set_status("  ".join(matches) if len(matches) > 1 else "")
        return True  # never let Tab move focus away from the command line

    def say(self, message: str) -> None:
        """Show a message to the presenter."""
        self._set_status(message)

    def _on_key_released(self, _c: Gtk.EventControllerKey, keyval: int, _code: int, _state: Gdk.ModifierType) -> None:
        """Alt pressed and released on its own shows or hides the menu bar."""
        if keyval in ALT_KEYS and self._alt_alone:
            self.execute("menubar")

    def _on_key(self, _c: Gtk.EventControllerKey, keyval: int, _code: int, state: Gdk.ModifierType) -> bool:
        self._alt_alone = keyval in ALT_KEYS
        if keyval == Gdk.KEY_Escape:
            self.vim.reset()
            self.show_main()
            return True
        if isinstance(self.get_focus(), Gtk.Editable) or state & (
            Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK
        ):
            return False
        keymap = {
            Gdk.KEY_Right: "next", Gdk.KEY_space: "next", Gdk.KEY_Page_Down: "next",
            Gdk.KEY_Left: "prev", Gdk.KEY_Page_Up: "prev", Gdk.KEY_Home: "first", Gdk.KEY_End: "last",
        }  # fmt: skip
        if keyval in keymap:
            self.execute(keymap[keyval])
            return True
        return self.vim_on and self._vim_key(keyval)

    def _vim_key(self, keyval: int) -> bool:
        char = chr(Gdk.keyval_to_unicode(keyval) or 0)
        action = self.vim.feed(char) if char else None
        if action is None:
            return False
        if action.name == "command-line":
            self._open_command()
        elif action.name != "pending":
            self.execute(action.line)
        return True

    def _open_command(self, prefill: str = ":") -> None:
        self.cmd.set_visible(True)
        self.cmd.set_text(prefill)
        self.cmd.grab_focus()
        self.cmd.set_position(-1)

    def _scroll(self, lines: int) -> None:
        if self.scroller is None:
            return
        adj = self.scroller.get_vadjustment()
        adj.set_value(adj.get_value() + lines * SCROLL_STEP)

    # ---- notes ----
    def poll_notes(self) -> None:
        """Reload and re-render the notes when the file changed."""
        if self.notes is None:
            return
        try:
            mtime = self.notes.stamp()
            if mtime == self._notes_mtime:
                return
            sections = self.notes.load()
        except (NotesError, OSError) as exc:
            self._set_status(str(exc))
            return
        self._install_notes(sections, mtime)

    def _install_notes(self, sections: list[Section], stamp: int) -> None:
        self._notes_mtime = stamp
        self._notes_generation += 1
        self._sections = sections
        self._textures.clear()
        self._rebuild_notes()
        threading.Thread(
            target=self._compile_math, args=(self._sections, self._notes_generation, self._math_color()), daemon=True
        ).start()

    def _formulas(self, sections: list[Section]) -> list[mathimg.Formula]:
        spans = [s for sec in sections for s in markdown.parse(sec.text)]
        return [mathimg.Formula(s.text, s.style == "display") for s in spans if s.style in ("math", "display")]

    def _math_color(self) -> str:
        """The notes' current text colour as ``#rrggbb``, so formulas stay readable in light and dark themes."""
        try:
            c = self.view.get_color() if self.view is not None else None
        except (AttributeError, TypeError):
            c = None
        if c is None:
            return mathimg.DEFAULT_FG
        return "#{:02x}{:02x}{:02x}".format(*(round(v * 255) for v in (c.red, c.green, c.blue)))

    def _recompile_math(self) -> bool:
        if not self._alive:
            return False
        self._notes_mtime = -1  # force a reload so the formulas are compiled in the new colour
        self.poll_notes()
        return False

    def _compile_math(self, sections: list[Section], generation: int, fg: str) -> None:
        images = mathimg.render(self._formulas(sections), fg=fg)
        GLib.idle_add(self._math_ready, images, generation)

    def _math_ready(self, images: dict[mathimg.Formula, Path], generation: int) -> bool:
        if not self._alive or generation != self._notes_generation:
            return False  # notes changed again while compiling
        try:
            self._textures = {f: Gdk.Texture.new_from_filename(str(p)) for f, p in images.items()}
        except GLib.Error as exc:
            self._set_status(tr("math image error: {error}").format(error=exc.message))
            return False
        self._rebuild_notes()
        return False

    def _rebuild_notes(self) -> None:
        adj = self.scroller.get_vadjustment() if self.scroller is not None else None
        keep = adj.get_value() if adj is not None else 0.0
        self.buffer.set_text("")
        for i, section in enumerate(self._sections):
            self.buffer.create_mark(f"sec{i}", self.buffer.get_end_iter(), True)
            for span in markdown.parse(section.text):
                self._insert_span(span)
            self.buffer.insert(self.buffer.get_end_iter(), "\n")
        if adj is not None:  # the scroller may be rebuilt or gone by then: look it up again when the idle runs
            GLib.idle_add(self._restore_scroll, keep)
        self._mark_current_section()

    def _insert_span(self, span: markdown.Span) -> None:
        end = self.buffer.get_end_iter()
        if span.style in ("math", "display"):
            texture = self._textures.get(mathimg.Formula(span.text, span.style == "display"))
            if texture is not None:
                self.buffer.insert_paintable(end, texture)
                return
            self.buffer.insert_with_tags_by_name(
                end, f"${span.text}$" if span.style == "math" else f"\n{span.text}\n", "raw"
            )
        elif span.style:
            self.buffer.insert_with_tags_by_name(end, span.text, span.style)
        else:
            self.buffer.insert(end, span.text)

    def _section_range(self, index: int) -> tuple[Gtk.TextIter, Gtk.TextIter]:
        start = self.buffer.get_iter_at_mark(self.buffer.get_mark(f"sec{index}"))
        nxt = self.buffer.get_mark(f"sec{index + 1}")
        return start, self.buffer.get_iter_at_mark(nxt) if nxt else self.buffer.get_end_iter()

    def _scroll_to_section(self, index: int) -> None:
        mark = self.buffer.get_mark(f"sec{index}")
        if mark is not None and self.view is not None:
            self.view.scroll_to_mark(mark, 0.0, True, 0.0, 0.0)

    def _current_section(self) -> int | None:
        """Index of the first notes section tied to the viewed slide."""
        return next((i for i, sec in enumerate(self._sections) if sec.slide == self.deck.view + 1), None)

    def _mark_current_section(self) -> None:
        if not self._sections:
            return
        self.buffer.remove_tag_by_name("current", self.buffer.get_start_iter(), self.buffer.get_end_iter())
        for i, section in enumerate(self._sections):
            if section.slide == self.deck.view + 1:
                self.buffer.apply_tag_by_name("current", *self._section_range(i))
        first = self._current_section()
        if first is not None:
            self._scroll_to_section(first)

    # ---- recovery ----
    def snapshot(self) -> dict[str, object]:
        """State written to disk: pages, timer, notes position, pane splits, layout and preferences."""
        return {
            **self.deck.to_dict(),
            "timer": self.timer.to_dict(),
            "slide_times": self.times.to_dict(),
            "notes_scroll": self.scroller.get_vadjustment().get_value() if self.scroller else 0.0,
            "panes": dict(self._pane),
            "layout": self.layout_mode,
            "previous": self.previous,
            "upcoming": self.upcoming,
            "vim": self.vim_on,
            "hidden": sorted(self.hidden),
            **self._changed_preferences(),
        }

    def restore(self, saved: dict[str, object]) -> None:
        """Apply saved console state (the deck is restored separately)."""
        self.timer.load(saved.get("timer"))
        self.times.load(saved.get("slide_times"))
        self._restore_preferences(saved)
        self._restore_view(saved)
        scroll = saved.get("notes_scroll")
        if isinstance(scroll, int | float) and not isinstance(scroll, bool):
            GLib.idle_add(self._restore_scroll, float(scroll))
        if isinstance(saved.get("vim"), bool):
            self.vim_on = bool(saved["vim"])
        self._sync_actions()
        self._tick()
        self.dirty = False

    def _restore_scroll(self, value: float) -> bool:
        if self._alive and self.scroller is not None:  # not in the drawing layout, or with the notes hidden
            self.scroller.get_vadjustment().set_value(value)
        return False

    def _restore_view(self, saved: dict[str, object]) -> None:
        panes = saved.get("panes")
        if isinstance(panes, dict):
            self._pane.update(
                {k: v for k, v in panes.items() if k in (layouts.COMPACT, layouts.WIDE) and isinstance(v, int)}
            )
        hidden = saved.get("hidden")
        if isinstance(hidden, list):
            self.hidden = {name for name in hidden if name in layouts.PANELS}
            self._apply_status_visibility()
        mode = saved.get("layout")
        if mode in layouts.MODES:
            self.layout_mode = str(mode)
            self._sketch_prev = layouts.AUTO  # what came before a restored drawing layout is not known
        for name, maximum in (("previous", layouts.MAX_PREVIOUS), ("upcoming", layouts.MAX_UPCOMING)):
            value = saved.get(name)
            if isinstance(value, int) and not isinstance(value, bool):
                setattr(self, name, layouts.clamp_count(value, maximum))
        self._apply_layout(force=True)
