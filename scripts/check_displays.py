"""Exercise both GTK windows with isolated state on an extended desktop."""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from lectos.config import Options
from lectos.gtk.app import Gtk, Launcher, pick_monitor
from lectos.gtk.projector import WindowProjector

MIN_MONITORS = 2


def pump(seconds: float) -> None:
    from gi.repository import GLib

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not GLib.MainContext.default().iteration(False):
            time.sleep(0.002)


def check(app: Gtk.Application, monitor: int | None, rounds: int) -> None:
    from gi.repository import Gdk

    launcher = Launcher(app, Options(), projector="gtk", windowed=False, monitor=monitor)
    pdf = Path(__file__).resolve().parents[1] / "examples/slides.pdf"
    start = time.perf_counter()
    launcher.begin(pdf, None)
    session = launcher.session
    assert session is not None
    assert isinstance(session.projector, WindowProjector)
    projector = session.projector.window
    console = session.console
    display = Gdk.Display.get_default()
    selected, _ = pick_monitor(monitor)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        pump(0.02)
        if (
            console.get_mapped()
            and projector.is_fullscreen()
            and display.get_monitor_at_surface(projector.get_surface()) == selected
        ):
            break
    else:
        raise RuntimeError(f"Fullscreen placement failed for monitor {monitor}")
    elapsed = (time.perf_counter() - start) * 1000
    shared = display.get_monitor_at_surface(console.get_surface()) == selected
    print(f"monitor={monitor} mapped_ms={elapsed:.0f} same_output={shared}", flush=True)
    console.execute("fullscreen on")
    pump(0.35)
    if not console.is_fullscreen() or display.get_monitor_at_surface(console.get_surface()) == selected:
        raise RuntimeError("Fullscreen console and projector must occupy separate monitors")
    console.execute("fullscreen off")
    for _ in range(rounds):
        console.execute("laser on")
        session.core.deck.set_laser((0.5, 0.5))
        console.execute("next")
        console.execute("overview")
        pump(0.03)
        console.execute("main")
        console.execute("search lectos")
        console.execute("blackout on")
        console.execute("blackout off")
        console.execute("laser off")
        pump(0.03)
    session.finish()
    pump(0.15)


def main() -> None:
    from gi.repository import Adw, Gio

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        os.environ["XDG_STATE_HOME"] = folder
        app = Adw.Application(application_id="org.lectos.displaycheck", flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.register()
        _, count = pick_monitor(None)
        if count < MIN_MONITORS:
            raise SystemExit("Two or more active monitors required")
        for monitor in (None, *range(count)):
            check(app, monitor, args.rounds)


if __name__ == "__main__":
    main()
