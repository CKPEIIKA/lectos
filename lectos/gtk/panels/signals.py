"""Signal connections owned by one GTK window or replaceable layout."""

from collections.abc import Callable

from gi.repository import GObject


class Signals:
    """Disconnect native callbacks before dropping the widgets they keep alive."""

    def __init__(self) -> None:
        self._handlers: list[tuple[GObject.Object, int]] = []

    def connect(self, source: GObject.Object, name: str, callback: Callable, *args: object) -> None:
        self._handlers.append((source, source.connect(name, callback, *args)))

    def until_close(self, window: GObject.Object) -> None:
        window.connect("close-request", lambda _window: self.clear() or False)

    def clear(self) -> None:
        for source, handler in self._handlers:
            source.disconnect(handler)
        self._handlers.clear()
