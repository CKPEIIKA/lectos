# LECTOS(1)

![lectos logo: a CRT connected to a projector](lectos/gtk/icons/hicolor/scalable/apps/lectos.svg)

## NAME

`lectos` — Linux presenter console and projector for PDF slides and lecture notes

## SYNOPSIS

```text
lectos [OPTIONS] [PDF|FOLDER] [NOTES.md|NOTES.tex]
lectos-tui [OPTIONS] PDF|FOLDER [NOTES.md|NOTES.tex]
```

## DESCRIPTION

`lectos` presents a compiled PDF with optional Markdown or Beamer notes. Choose GTK or terminal for the console and GTK,
Zathura, or no projector independently. The GTK console adds slide previews, notes, search, overview, a timer, drawing,
and presentation recovery. Lectos reads Beamer notes but never compiles slides or edits the `.tex` file.

Use **Open…** or `Ctrl+O` to choose a PDF, notes (`.md` or `.tex`), or both files together. To open a folder,
browse into it and choose **Open This Folder**. You can also drop files or a folder onto the window.
During a talk, Lectos asks before switching slides or notes. See the [notes examples](docs/usage.md#dropping-slides-and-notes).

![Lectos sample presentation with speaker notes, laser pointer, frozen audience view, and slide overview](docs/screenshots/lectos.gif)

This project is vibe-coded. Treat the documented support boundaries and quality gates as the source of truth, and
verify behavior for your use case.

## INSTALLATION

The GTK interface needs Python 3.13+, GTK 4, libadwaita 1.4+, PyGObject, Pycairo and the Poppler GObject typelib.
The terminal console with no GTK projector needs Python and `pdfinfo`. Optional tools are
`latex` and `dvipng` for formula images, `zathura` for the alternative projector, `pdftotext` for slide text,
and `pdftoppm` with `chafa` for [terminal previews](docs/usage.md#terminal-previews) in Kitty, Foot or Unicode blocks.

Install from GitHub with `pipx`:

```bash
pipx install --python python3.13 --system-site-packages "lectos @ git+https://github.com/CKPEIIKA/lectos.git"
```

PyGObject and Poppler come from the system, so keep `--system-site-packages` enabled. From a local checkout, one
command installs `lectos` and `lectos-tui` into `~/.local/bin` and the man pages for the user (run it again after
`git pull` to update; needs `pipx`):

```bash
./scripts/install.sh
```

The script checks GTK imports before installation. Set `LECTOS_PYTHON` to choose another Python for a new
installation. Updates reuse the existing pipx interpreter. For a terminal-only install, use the pipx command above.

For development, install `uv` and run:

```bash
git clone https://github.com/CKPEIIKA/lectos.git
cd lectos
uv venv --system-site-packages --python /usr/bin/python3.13
uv sync --locked
```

## EXAMPLES

```bash
lectos                                  # choose slides and notes
lectos slides.pdf                      # use notes next to the PDF, if present
lectos slides.pdf notes.md             # name the notes explicitly
lectos talk/                           # choose slides and notes from a folder
lectos-tui slides.pdf notes.tex        # terminal console with Zathura
```

With a source checkout, run these commands with `uv run` (for example, `uv run lectos examples/slides.pdf`).

On macOS, set up the checkout once with Homebrew's Python so the project environment can import its GTK bindings.
If you have a `.venv` that uses a different Python, move it aside before creating the new one.

```bash
brew install uv pygobject3 gtk4 libadwaita poppler
uv venv --system-site-packages --python "$(brew --prefix)/bin/python3"
uv sync --locked
```

Then run `uv run lectos` to open the chooser or `uv run lectos examples/slides.pdf` to open the sample deck.

Press `s` for the drawing layout, then drag on the large slide preview. Use `--projector none` for a single
GTK window with local drawing. For a terminal-only session, use
`--console tui --projector none` with Poppler's `pdfinfo` installed.
Second-monitor behavior on macOS still needs a manual check.

## KEYS

| Key | Action |
|---|---|
| `Ctrl+O` (GTK) | Open slides, notes, or a folder |
| Arrows, Space, Page Up/Down, Home/End | Navigate slides |
| `:` | Open the command line; Tab completes and `:help` lists commands |
| `o`, `/` | Overview, search |
| `z`, `b`, `B` | Freeze, blackout, chalkboard |
| `d`, `e`, `p`, `s` | Mouse drawing, eraser, laser, drawing layout |
| `E`, `S`, `t`, `f`, `F` | Edit notes, settings, timer, projector fullscreen, console fullscreen |

Vim keys are on by default in GTK and always on in the terminal. Feature support depends on the selected console and
projector. With two monitors, the GTK projector opens fullscreen on the last one; with one, it stays windowed.

## FILES

- `$XDG_CONFIG_HOME/lectos/options.toml` — interface, layout, drawing, and projector options.
- `$XDG_STATE_HOME/lectos/` — presentation recovery, ink, and edits to Beamer notes; the `.tex` source stays untouched.
- `examples/` — sample slides, notes, and configuration.

## SEE ALSO

- [Performance and release checks](docs/performance.md) — benchmarks, installation and dual displays.
- [User guide](docs/usage.md) — layouts, notes, drawing, configuration, and screenshots.
- [lectos(1)](man/lectos.1), [lectos-tui(1)](man/lectos-tui.1) — command-line reference; read locally with `man -l man/lectos.1`.
- [TODO](docs/TODO.md), [DONE](docs/DONE.md) — backlog and completion history.

## DEVELOPMENT

```bash
uv sync --group dev
./scripts/quality.sh
```

GTK tests need a display.

## CREDITS

lectos was inspired by [pympress](https://github.com/Cimbali/pympress), by Cimbali and contributors. Its presenter
console, current and next slide previews, notes, timer, clickable PDF links, and Beamer notes pages drew on ideas from
pympress. lectos shares no code with it.

## LICENSE

GPL-3.0-only; see [LICENSE](LICENSE).
