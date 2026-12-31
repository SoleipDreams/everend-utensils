"""Mide «Escanear con el celular» con fotos inventadas: esquinas, falsos recortes, texto leído, peso y tiempo.

Uso, desde la raíz: python tests/measure_photo_scan.py CARPETA [--ocr] [--seeds N]
En CARPETA quedan los PDF y una lámina de cada modo para mirarlos.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import cv2
import fitz
import numpy as np

from scan_samples import CASES, EMPTY, corner_error, draw_page, take_photo, without_document
from src.core.models import CancellationToken
from src.processors.ocr_engine import OcrSession
from src.processors.photo_scan import scan_to_pdf
from src.processors.photo_scan_detect import find_sheet


def words_found(text: str, truth: str) -> float:
    """Parte de las palabras verdaderas que se leyeron, sin contar el orden: un recibo se puede leer por columnas."""
    split = lambda value: Counter(re.findall(r"\w+", value.lower()))  # noqa: E731
    expected = split(truth)
    return sum((expected & split(text)).values()) / sum(expected.values())


def measure_corners(seeds: int) -> None:
    errors: dict[str, list[float]] = {}
    missed: Counter[str] = Counter()
    for name, kind, options in CASES:
        for seed in range(1, seeds + 1):
            changes = np.random.default_rng(seed * 100 + len(name))
            tilt = np.array(options.get("tilt", (12, -8))) + changes.uniform(-8, 8, 2) * (seed > 1)
            roll = options.get("roll", 4) + changes.uniform(-12, 12) * (seed > 1)
            page, text = draw_page(kind, seed)
            photo = take_photo(page, text, **{**options, "tilt": tuple(tilt), "roll": roll, "seed": seed})
            sheet = find_sheet(photo.image)
            if sheet.found:
                errors.setdefault(name, []).append(corner_error(sheet.corners, photo) * 100)
            else:
                missed[name] += 1
    print(f"\nEsquinas: error medio y máximo en % de la diagonal, {seeds} fotos por caso")
    for name, _, _ in CASES:
        values = errors.get(name, [])
        print(f"  {name:26}", f"{np.mean(values):.2f} / {max(values):.2f}" if values else "-", f"| foto completa: {missed[name]}")
    everything = [value for values in errors.values() for value in values]
    print(f"  TOTAL recortadas {len(everything)}: medio {np.mean(everything):.3f}, más de 1 %: {sum(value > 1 for value in everything)}; sin recortar: {sum(missed.values())}")
    crops = [kind for kind in EMPTY for seed in range(1, seeds + 1) if find_sheet(without_document(kind, seed)).found]
    print(f"  Recortes falsos en fotos sin bordes de hoja: {len(crops)} de {len(EMPTY) * seeds} {crops}")


def contact_sheet(document: fitz.Document, target: Path) -> None:
    tiles = []
    for page in document:
        pixels = page.get_pixmap(dpi=60, alpha=False)
        image = np.frombuffer(pixels.samples, np.uint8).reshape(pixels.height, pixels.width, 3)[:700, :700, ::-1]
        tiles.append(cv2.copyMakeBorder(image, 2, 702 - image.shape[0], 2, 702 - image.shape[1], cv2.BORDER_CONSTANT, value=(0, 0, 200)))
    while len(tiles) % 6:
        tiles.append(tiles[0] * 0)
    cv2.imwrite(str(target), np.vstack([np.hstack(tiles[index:index + 6]) for index in range(0, len(tiles), 6)]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ocr", action="store_true")
    parser.add_argument("--seeds", type=int, default=4)
    options = parser.parse_args()
    options.folder.mkdir(parents=True, exist_ok=True)
    if options.seeds:
        measure_corners(options.seeds)
    files, truths = [], []
    for index, (_, kind, settings) in enumerate(CASES):
        page, text = draw_page(kind, 1)
        width, height = settings.get("size", (1200, 1600))
        photo = take_photo(page, text, **{**settings, "size": (width * 2, height * 2), "seed": 10 + index})
        # Cada foto necesita su propio nombre: el OCR de Windows puede devolver el contenido anterior de una ruta reutilizada.
        files.append(options.folder / f"{time.time_ns()}_{index:02d}.jpg")
        cv2.imwrite(str(files[-1]), photo.image, [cv2.IMWRITE_JPEG_QUALITY, 92])
        truths.append(text)
    before = [0.0] * len(files)
    if options.ocr:
        with OcrSession() as session:
            before = [words_found(" ".join(word.text for word in session.recognize(path)), truth) for path, truth in zip(files, truths)]
    after = {}
    for mode in ("auto", "bw"):
        output = options.folder / f"{time.time_ns()}_{mode}.pdf"
        started = time.time()
        scan_to_pdf(files, {"scan_mode": mode, "recognize_text": options.ocr}, lambda _name: output, lambda _value: None, CancellationToken())
        print(f"\n{mode}: {(time.time() - started) / len(files):.2f} s por foto, {output.stat().st_size / 1024 / len(files):.0f} KB por página")
        with fitz.open(output) as document:
            after[mode] = [words_found(page.get_text(), truth) for page, truth in zip(document, truths)]
            contact_sheet(document, options.folder / f"{mode}.jpg")
    if options.ocr:
        print("\nPalabras leídas: foto original -> automático / blanco y negro")
        for index, (name, _, _) in enumerate(CASES):
            print(f"  {name:26} {before[index]:.2f} -> {after['auto'][index]:.2f} / {after['bw'][index]:.2f}")


if __name__ == "__main__":
    main()
