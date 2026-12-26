"""Measure offscreen Lectos rendering and optionally compare the two native PDF engines."""

from __future__ import annotations

import argparse
import json
import resource
import statistics
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import cairo

from lectos.draw.stage import Stage
from lectos.gtk.pdfdoc import PdfDoc, Poppler
from lectos.model.deck import Deck
from lectos.model.ink import Ink, slide_layer

WIDTH, HEIGHT = 1920, 1080
SAMPLES = 60


def timings(draw: Callable[[int], object], count: int = SAMPLES) -> dict[str, float]:
    samples = []
    cpu = time.process_time()
    for i in range(count):
        start = time.perf_counter()
        draw(i)
        samples.append(1000 * (time.perf_counter() - start))
    return {
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(sorted(samples)[int(0.95 * count)], 3),
        "cpu_ms_per_frame": round(1000 * (time.process_time() - cpu) / count, 3),
    }


def synthetic(path: Path) -> None:
    with cairo.PDFSurface(str(path), 960, 540) as surface:
        cr = cairo.Context(surface)
        for i in range(500):
            cr.move_to(50, 50)
            cr.show_text(f"Page {i + 1}")
            if i == 0:
                for n in range(4000):
                    cr.set_source_rgb(n % 13 / 13, 0.4, 0.6)
                    cr.arc(10 + n % 100 * 9, 80 + n // 100 * 10, 4, 0, 6.2832)
                    cr.fill()
            cr.show_page()


def benchmark(path: Path, compare: bool) -> dict[str, object]:
    start = time.perf_counter()
    doc = PdfDoc(path, "none")
    result: dict[str, object] = {"open_ms": round(1000 * (time.perf_counter() - start), 3), "pages": doc.pages}
    deck, ink = Deck(doc.pages), Ink()
    stage = Stage(doc, deck, ink)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, WIDTH, HEIGHT)

    def draw(page: int) -> None:
        stage.draw(cairo.Context(surface), page, WIDTH, HEIGHT)

    def laser(i: int) -> None:
        deck.set_laser((i / SAMPLES, 0.5))
        draw(0)

    def pen(i: int) -> None:
        ink.extend(slide_layer(0), float(i + 1), 30.0, 1.0)
        draw(0)

    result["first_page"] = timings(draw, 1)
    deck.set_laser_on(True)
    result["laser"] = timings(laser)
    deck.set_laser_on(False)
    ink.begin(slide_layer(0), 0.0, 30.0, 1.0)
    result["pen"] = timings(pen)
    result["page_turn"] = timings(lambda i: draw((i + 1) % doc.pages))
    result["peak_rss_kib_linux"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if compare:
        result.update(engines(path))
    return result


def engines(path: Path) -> dict[str, object]:
    import pymupdf

    doc = PdfDoc(path, "none")
    scale, _, _ = doc.fit(0, WIDTH, HEIGHT)

    def poppler(_i: int) -> None:
        surface = cairo.ImageSurface(cairo.FORMAT_RGB24, WIDTH, HEIGHT)
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        doc.paint(cr, 0)

    with pymupdf.open(str(path)) as other:
        page = other[0]
        matrix = pymupdf.Matrix(scale, scale)
        return {
            "poppler": Poppler.get_version(),
            "mupdf": pymupdf.version[1],
            "poppler_page": timings(poppler),
            "mupdf_page": timings(lambda _: page.get_pixmap(matrix=matrix)),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, nargs="?")
    parser.add_argument("--compare", action="store_true", help="also measure page 1 with PyMuPDF and Poppler")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        path = args.pdf or Path(folder) / "500.pdf"
        if not args.pdf:
            synthetic(path)
        print(json.dumps(benchmark(path, args.compare), indent=2))


if __name__ == "__main__":
    main()
