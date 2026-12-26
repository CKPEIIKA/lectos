# Performance and release checks

## Reproduce the measurements

Run these commands from a development checkout with system GTK bindings.

```sh
uv run python scripts/benchmark.py
uv run python scripts/benchmark.py --compare examples/slides.pdf
uv run python scripts/benchmark.py --compare
```

The default input is a temporary 500-page PDF. Page one has 4,000 filled circles and the rest have page numbers.
An explicit PDF replaces this fixture. The benchmark uses full pages even for split Beamer decks.
Only `--compare` needs PyMuPDF. The application has no dependency on it.

The JSON output measures opening a PDF, drawing the first frame once, then 60 frames each of moving a laser,
extending one stroke and advancing through the deck. Page turns wrap on short decks. Each frame draws to one
1920 × 1080 Cairo surface. CPU time is process time per frame. Linux peak RSS includes fixture creation and excludes
the optional engine comparison. These measurements omit GTK input, second-window rendering, composition and scanout.

### Reference run on Linux, 2026-12-26

| Measurement | Example, 8 pages | Synthetic, 500 pages |
|---|---:|---:|
| Open PDF, ms | 26.9 | 44.6 |
| First frame, ms | 33.8 | 294.0 |
| Laser median / p95, ms | 3.75 / 4.08 | 3.37 / 3.50 |
| Pen median / p95, ms | 4.13 / 4.68 | 3.49 / 8.04 |
| Page turn median / p95, ms | 2.91 / 26.25 | 8.87 / 18.72 |
| Laser CPU, ms per frame | 3.71 | 3.38 |
| Peak RSS, MiB | 120 | 180 |
| Poppler 26.11.0 median, ms | 10.77 | 207.04 |
| MuPDF 1.28.6 median, ms | 11.68 | 308.71 |

The last two rows repeatedly rasterize page one at the same scale without the Lectos cache. Poppler paints
into a new Cairo RGB24 surface and PyMuPDF creates a new RGB pixmap. Allocation, pixel format and rounding
differ. The results describe these decks and bindings only. Check representative lecture PDFs before changing engines.

## Runtime decisions

Keep Poppler. It handles slide rendering, vector PDF export, annotations, text selection by slide half and links.
The comparison showed no benefit from changing engines on these inputs. Keep libadwaita in the GTK interface.
It supplies the window and toolbar structure, preference rows, dialogs, banners, toasts and theme handling across
five modules. Removing it would leave GTK, PyGObject, Cairo and Poppler in place. The terminal console with
Zathura or no projector already avoids the GTK imports.

`PdfDoc` owns the slide cache. Each document keeps at most 12 recently used frames and 96 MiB of frame pixels,
keyed by page, viewport, device scale and transform. An oversized frame draws directly. A successful reload
or closing the console clears both the frame cache and the separate 256-entry thumbnail cache. `Stage` draws live ink and laser
after painting the cached page. A cold complex page can still take hundreds of milliseconds.

`lectos/gtk/panels` owns menu models, the recycled overview grid and the PDF export worker. Search indexing and
embedded-note discovery run one page per idle callback on the GTK thread. PDF export uses a private Poppler
document, a copy of the ink and a cancellation flag checked between pages. GTK receives completion on the main loop.
Opening files, rendering a cold page, matching indexed text, saving session state and PNG export remain synchronous.

## Installation and displays

```sh
scripts/check_install.sh
uv run python scripts/check_displays.py --rounds 25
```

The Linux install check uses temporary pipx, data and configuration directories. It runs the installer twice,
checks both launchers and manuals, and imports the installed GTK application. The display check opens the example
on an extended desktop with isolated presentation state. It tries the default projector output and every monitor
index, reports time from deck launch to window mapping and whether the windowed console overlaps the projector
output, then verifies fullscreen separation. It exercises navigation, laser, overview, search and blackout.

On two virtual Mutter outputs (1600 × 900 and 1280 × 720), the projector followed all three selections. Mutter
initially placed the windowed console on output 0. With output 0 selected for projection, press `F` to move the
fullscreen console to the other output. Always check placement before admitting the audience.

## Deck replacement and memory

On Xvfb with the Cairo renderer, the test repeatedly opened the example PDF in wide layout with a GTK
projector, moved the pointer across the preview and filmstrip, opened and closed overview, then confirmed
a PDF replacement. Peak resident memory in MiB came from Linux `ru_maxrss`.

| Run | Switch 1 | Switch 31 | Switch 65 |
| --- | ---: | ---: | ---: |
| Cache cleanup alone | 192 | 442 | — |
| Session and widget cleanup | 197 | 239 | 239 |

During teardown the console empties its display buffer, detaches layout gestures and ink listeners,
disconnects GTK callbacks and releases the overview model. An idle callback collects Python cycles
after replacement. Native allocations can be large enough to matter well before Python triggers collection.
The regression test checks weak references after processing pending GTK events.
The historical GTK fault did not recur. Peak RSS depends on the renderer, deck and allocator.
The per-document frame budget places no limit on total process memory.

Before release, repeat on a physical extended desktop with the target projector and stylus. Check both monitor
orders, mixed scale factors, pressure, eraser, and drawing latency over dense figures. For the intermittent native
crash, exercise closing and replacing windows with the pointer over the disappearing surface. Record GTK version,
compositor, steps, the state directory's crash.log and any available native backtrace.
