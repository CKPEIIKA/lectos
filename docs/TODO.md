# TODO

Unfinished work only. Keep tasks concrete, prioritized, and verifiable. Move completed work to `DONE.md`.

## P0: Xournal++/pympress-style conveniences (each one configurable in `options.toml` and, where it is a console setting, in Settings)

- [ ] Support custom `#rrggbb` swatches in the pen palette.
- [ ] Text boxes on a slide (`text` tool): placed with a click, stored as ink, exported.
- [ ] Select, move and delete strokes (`select` tool) with undo.
- [ ] Embedded media playback from the PDF (videos), opt-in `[console] media`.
- [ ] Menu key hints follow rebound keys; an editor for `[keys]` in Settings; zoom that follows the pointer or pans.
- [ ] Pen pressure curve (`[drawing] pressure`), tablet button mapping, palm rejection option.

## P0: crash audit follow-up

- [ ] A rare segfault in libgtk-4 (event with no surface) remains: seen once in the field (Oct 13) and once in ~60 stress runs. Window replacement now waits for input dispatch. Reproduce the original failure with a live pointer and collect a symbolized native stack if it recurs. Core dumps: `coredumpctl`; `crash.log` in the state folder now records Python tracebacks of fatal signals.

## P1: presenter features

- [ ] Layout: user-defined arrangements beyond compact/wide (which panes where), and a layout for a vertical portrait screen.
- [ ] Run `uv run python scripts/check_displays.py` with a physical projector. Verify placement and check pressure, the eraser end and latency over dense figures with a stylus.
- [ ] Ink: keep it attached to the right slide when the deck is recompiled and slides move (match by slide text) and eraser by area instead of whole strokes.

## Terminal console follow-ups

- [ ] Kitty/Sixel previews (`chafa -f kitty|sixel`) when the terminal supports them, with a safe capability check that does not read the terminal.
- [ ] Terminal console: render math notes as images in Kitty-capable terminals; mouse support; a way to aim a laser from the terminal.
- [ ] Zathura projector: blackout (a reliable method), chalkboard-less ink via `HighlightRects`, presentation mode toggle; test `fullscreen` on a real second monitor.
- [ ] Optional `--projector` autodetection: use Zathura when GTK is missing.

## Unprioritized

- [ ] Notes on separate PDF pages (`\setbeameroption{show notes}`) and a separate notes PDF; embedded video/media.

- [ ] Timing statistics broken down by sections; flag slides far over their share.

## Follow-ups


- [ ] Filmstrip: mark section boundaries; keep the viewed slide centred when more are requested than fit.
- [ ] Let the user hide whole menu sections and rename header groups in `options.toml` (the header is already configurable).

- [ ] Beamer notes: `\begin{note}` environments, `\note<N>` overlay-specific notes, `\input` of other .tex files, and a visible warning when the frame count differs from the `.nav` page map.
- [ ] Typst notes input.

- [ ] Align inline formula images to the text baseline (use `dvipng --depth*`), and fit display formulas wider than the pane.
- [ ] Notes Markdown: tables, nested lists, code blocks, footnotes, images; or a Pandoc-to-PDF notes mode.
- [ ] Notes sections relative to long notes: next/previous section keys, outline.
- [ ] Search: highlight hit rectangles on slides (`Poppler.Page.find_text`).
- [ ] A control channel (`lectosctl`) so other tools or key bindings can drive a running session.
