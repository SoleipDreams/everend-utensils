"""Herramientas PDF de documento completo: OCR, protección, tablas y comparación."""

from __future__ import annotations

import difflib
import secrets
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional

import fitz
from PIL import Image, ImageChops

from .ocr_engine import OcrSession, OcrWord
from .pdf_processor import PDFProcessor
from .pdf_signature import remove_signatures
from .xlsx_writer import write_workbook


Progress = Optional[Callable[[int], None]]

_REMOVED = (0.86, 0.2, 0.2)
_ADDED = (0.1, 0.55, 0.3)
_INK = (0.086, 0.157, 0.267)


def _report(callback: Progress, done: int, total: int) -> None:
    if callback:
        callback(int(done * 100 / max(1, total)))


class PDFTools:
    # ---------------------------------------------------------------- OCR
    @staticmethod
    def needs_ocr(page: fitz.Page) -> bool:
        """Una página con imagen y casi sin letras se considera escaneada."""
        if len(page.get_text().split()) >= 5:
            return False
        return bool(page.get_images() or page.get_drawings())

    @classmethod
    def ocr_pdf(
        cls, source: Path, output: Path, language: str = "auto", all_pages: bool = False,
        progress: Progress = None, cancellation_token: Any = None, session_factory: Callable[[str], OcrSession] = OcrSession,
    ) -> dict[str, Any]:
        """Añade una capa de texto invisible, así que la página se ve igual y se puede buscar y copiar."""
        with PDFProcessor._open(source) as document:
            targets = [page.number for page in document if all_pages or cls.needs_ocr(page)]
            if not targets:
                return {"pages": 0, "words": 0}
            words = 0
            recognized = []
            with session_factory(language) as session, tempfile.TemporaryDirectory(prefix="everend-ocr-") as workspace:
                for done, number in enumerate(targets):
                    if cancellation_token:
                        cancellation_token.raise_if_cancelled()
                    page = document[number]
                    longest = max(page.rect.width, page.rect.height)
                    zoom = min(300 / 72, (session.max_dimension - 2) / longest)
                    image = Path(workspace) / f"{number}.png"
                    page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False).save(image)
                    found = session.recognize(image)
                    image.unlink()
                    if all_pages:
                        found = cls._without_existing_text(page, found, zoom)
                    if found:
                        cls._write_layer(page, found, zoom)
                        words += len(found)
                        recognized.append(number + 1)
                    _report(progress, done + 1, len(targets))
            if not words:
                return {"pages": 0, "words": 0, "note": "No se reconoció texto en las páginas escaneadas."}
            remove_signatures(document)
            document.subset_fonts()
            document.save(output, garbage=3, deflate=True)
        return {"pages": len(recognized), "words": words}

    @staticmethod
    def _without_existing_text(page: fitz.Page, words: list[OcrWord], zoom: float) -> list[OcrWord]:
        """Sustituye una capa invisible anterior y descarta lo que ya es texto visible, para no duplicar nada."""
        visible, hidden = [], []
        for span in page.get_texttrace():
            box = fitz.Rect(span["bbox"])
            (hidden if span["type"] == 3 else visible).append(box)
        kept = []
        for word in words:
            center = fitz.Point((word.x + word.width / 2) / zoom, (word.y + word.height / 2) / zoom) * page.derotation_matrix
            if not any(center in box for box in visible):
                kept.append(word)
        # Al borrar por área se perdería un texto visible que toque la capa anterior; esa parte se conserva.
        removable = [box for box in hidden if not any(box.intersects(other) for other in visible)]
        if kept and removable:
            for box in removable:
                page.add_redact_annot(box, fill=False, cross_out=False)
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE, text=fitz.PDF_REDACT_TEXT_REMOVE)
        return kept

    @staticmethod
    def _write_layer(page: fitz.Page, words: list[OcrWord], zoom: float) -> None:
        """Escribe cada línea con un solo tamaño y línea base, para que después se pueda editar como un texto normal."""
        fonts = {"helv": fitz.Font("helv")}
        lines: dict[int, list[tuple[OcrWord, str]]] = {}
        for word in words:
            text = "".join(character for character in word.text if character.isprintable()).strip()
            if text and word.width > 0:
                lines.setdefault(word.line, []).append((word, text))

        def font_for(text: str) -> str:
            # Helvetica estándar no necesita incrustarse, pero solo cubre Latin-1.
            if all(ord(character) < 256 for character in text):
                return "helv"
            if all(fonts["helv"].has_glyph(ord(character)) for character in text):
                fonts.setdefault("ocrlatin", fonts["helv"])
                return "ocrlatin"
            fonts.setdefault("ocruniversal", fitz.Font("cjk"))
            return "ocruniversal"

        shape = page.new_shape()
        for line in lines.values():
            entries = [(word, text, font_for(text)) for word, text in line]
            natural = sum(fonts[name].text_length(text, fontsize=1) for _, text, name in entries)
            tallest = max(word.height for word, _, _ in entries) / zoom
            # El ancho da el tamaño real: la altura del cuadro depende de qué letras tenga la palabra.
            size = sum(word.width for word, _, _ in entries) / zoom / natural if natural else tallest
            size = max(2.0, min(tallest * 1.6, max(tallest * 0.7, size)))
            resting = sorted((word.y + word.height) / zoom for word, text, _ in entries if not set(text) & set("gjpqyçQ,;()[]{}|/@$_"))
            bottom = resting[len(resting) // 2] if resting else max(word.y + word.height for word, _, _ in entries) / zoom - size * 0.21
            for word, text, name in entries:
                width = fonts[name].text_length(text, fontsize=size)
                stretch = word.width / zoom / width
                if abs(stretch - 1) < 0.12:
                    stretch = 1.0
                # Una línea inclinada conserva la altura de cada palabra.
                own = (word.y + word.height) / zoom
                baseline = fitz.Point(word.x / zoom, bottom if abs(own - bottom) < size * 0.35 else own) * page.derotation_matrix
                if name != "helv":
                    page.insert_font(fontname=name, fontbuffer=fonts[name].buffer)
                shape.insert_text(baseline, text + " ", fontsize=size, fontname=name, render_mode=3, morph=(baseline, fitz.Matrix(stretch, 1) * fitz.Matrix(page.rotation)))
        shape.commit(overlay=True)

    # --------------------------------------------------------- Contraseñas
    @staticmethod
    def protect_pdf(source: Path, output: Path, password: str, allow_print: bool = True, allow_copy: bool = False, allow_modify: bool = False) -> Path:
        if len(password.encode("utf-8")) > 127:
            raise ValueError("La contraseña es demasiado larga. Usa menos de 128 caracteres.")
        with PDFProcessor._open(source) as document:
            permissions = fitz.PDF_PERM_ACCESSIBILITY
            if allow_print:
                permissions |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
            if allow_copy:
                permissions |= fitz.PDF_PERM_COPY
            if allow_modify:
                permissions |= fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ASSEMBLE
            remove_signatures(document)
            # Con la clave de propietario se saltan los permisos: es aleatoria y no se conserva.
            document.save(output, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=secrets.token_urlsafe(24), permissions=permissions)
        return output

    @staticmethod
    def unlock_pdf(source: Path, output: Path, password: str) -> Path:
        try:
            document = fitz.open(source)
        except (fitz.FileDataError, fitz.EmptyFileError) as exc:
            raise ValueError("El archivo está dañado o no es un PDF válido.") from exc
        with document:
            if not document.needs_pass and not document.metadata.get("encryption"):
                raise ValueError("Este PDF no tiene contraseña.")
            if document.needs_pass and not document.authenticate(password):
                raise PermissionError("La contraseña no es correcta.")
            remove_signatures(document)
            document.save(output, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
        return output

    # -------------------------------------------------------------- Tablas
    @staticmethod
    def _scanned_lines(page: fitz.Page) -> list[tuple[fitz.Point, fitz.Point]]:
        """Busca en la imagen de una página escaneada las líneas rectas que forman sus tablas."""
        try:
            import cv2
            import numpy
        except ImportError:
            return []
        zoom = 2.0
        pixels = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, colorspace=fitz.csGRAY)
        image = numpy.frombuffer(pixels.samples, dtype=numpy.uint8).reshape(pixels.height, pixels.stride)[:, : pixels.width]
        ink = cv2.adaptiveThreshold(cv2.bitwise_not(image), 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 25, -12)
        lines = []
        for kernel in ((int(40 * zoom), 1), (1, int(14 * zoom))):
            straight = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, kernel))
            for contour in cv2.findContours(straight, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
                x, y, width, height = cv2.boundingRect(contour)
                if min(width, height) > 6 * zoom and kernel[1] > 1:
                    continue  # un trazo grueso es una letra grande o una figura, no un borde
                if kernel[0] > 1:
                    ends = (x, y + height / 2), (x + width, y + height / 2)
                else:
                    ends = (x + width / 2, y), (x + width / 2, y + height)
                lines.append(tuple(fitz.Point(*end) / zoom * page.derotation_matrix for end in ends))
        return lines

    @staticmethod
    def tables_to_excel(source: Path, output: Path, progress: Progress = None, cancellation_token: Any = None) -> dict[str, Any]:
        sheets: list[tuple[str, list[list[str]]]] = []
        with PDFProcessor._open(source) as document:
            scanned = all(PDFTools.needs_ocr(page) for page in document)
            for page in document:
                if cancellation_token:
                    cancellation_token.raise_if_cancelled()
                position = 0
                # Tras el OCR, los bordes de la tabla siguen siendo parte de la imagen.
                scan = bool(page.get_images()) and not page.get_drawings() and page.get_text().strip()
                for table in page.find_tables(add_lines=PDFTools._scanned_lines(page) if scan else None).tables:
                    rows = [[str(cell or "").strip() for cell in row] for row in table.extract()]
                    rows = [row for row in rows if any(row)]
                    if len(rows) < 2 or max(len(row) for row in rows) < 2:
                        continue
                    position += 1
                    sheets.append((f"Página {page.number + 1} - Tabla {position}", rows))
                _report(progress, page.number + 1, len(document))
        if sheets:
            write_workbook(output, sheets)
            return {"tables": len(sheets), "rows": sum(len(rows) for _, rows in sheets)}
        return {"tables": 0, "note": "El PDF parece escaneado. Usa antes «Reconocer texto (OCR)»." if scanned else "No se encontraron tablas con bordes o columnas claras."}

    # --------------------------------------------------------- Comparación
    @classmethod
    def compare_pdfs(cls, before: Path, after: Path, output: Path, progress: Progress = None, cancellation_token: Any = None) -> dict[str, Any]:
        """Crea un PDF con las páginas enfrentadas y las diferencias marcadas."""
        with PDFProcessor._open(before) as old, PDFProcessor._open(after) as new, fitz.open() as report:
            old_words, new_words = cls._words(old), cls._words(new)
            changes: list[dict[str, Any]] = []
            old_marks: dict[int, list[fitz.Rect]] = {}
            new_marks: dict[int, list[fitz.Rect]] = {}
            pairs: dict[int, dict[int, int]] = {}
            for tag, a0, a1, b0, b1 in cls._diff([word[1] for word in old_words], [word[1] for word in new_words]):
                if tag == "equal":
                    for a, b in zip(range(a0, a1), range(b0, b1)):
                        votes = pairs.setdefault(new_words[b][0], {})
                        votes[old_words[a][0]] = votes.get(old_words[a][0], 0) + 1
                    continue
                removed, added = old_words[a0:a1], new_words[b0:b1]
                for marks, words in ((old_marks, removed), (new_marks, added)):
                    for page, _, box in words:
                        marks.setdefault(page, []).append(box)
                changes.append({
                    "type": "modified" if removed and added else "removed" if removed else "added",
                    "page_before": removed[0][0] + 1 if removed else None, "page_after": added[0][0] + 1 if added else None,
                    "before": " ".join(word[1] for word in removed)[:300], "after": " ".join(word[1] for word in added)[:300],
                })
            if cancellation_token:
                cancellation_token.raise_if_cancelled()
            layout = cls._align(len(old), len(new), pairs)
            visual = 0
            for done, (left, right) in enumerate(layout):
                if cancellation_token:
                    cancellation_token.raise_if_cancelled()
                if left is not None and right is not None:
                    boxes = cls._visual_differences(old[left], new[right], old_marks.get(left, []), new_marks.get(right, []))
                    if boxes:
                        visual += 1
                        old_marks.setdefault(left, []).extend(boxes)
                        new_marks.setdefault(right, []).extend(boxes)
                        changes.append({"type": "visual", "page_before": left + 1, "page_after": right + 1, "before": "", "after": ""})
                cls._facing_page(report, old, new, left, right, old_marks, new_marks)
                _report(progress, done + 1, len(layout))
            missing = [left + 1 for left, right in layout if right is None]
            extra = [right + 1 for left, right in layout if left is None]
            summary = {
                "identical": not changes and not missing and not extra,
                "changes": len(changes),
                "modified": sum(change["type"] == "modified" for change in changes),
                "added": sum(change["type"] == "added" for change in changes),
                "removed": sum(change["type"] == "removed" for change in changes),
                "visual_pages": visual, "removed_pages": missing, "added_pages": extra,
                "differences": changes[:100],
            }
            cls._summary_page(report, before, after, summary)
            report.save(output, garbage=3, deflate=True)
        return summary

    @staticmethod
    def _words(document: fitz.Document) -> list[tuple[int, str, fitz.Rect]]:
        return [
            (page.number, word[4].replace("\xa0", " ").strip(), fitz.Rect(word[:4]) * page.rotation_matrix)
            for page in document
            for word in page.get_text("words", sort=True)
        ]

    @staticmethod
    def _diff(old: list[str], new: list[str]) -> list[tuple[str, int, int, int, int]]:
        """Compara primero por bloques y afina dentro de cada cambio: así los documentos largos siguen siendo rápidos."""
        def blocks(words: list[str]) -> list[tuple[int, int]]:
            limits, start = [], 0
            for index, word in enumerate(words):
                if word[-1:] in ".:;?!" or index - start >= 24:
                    limits.append((start, index + 1))
                    start = index + 1
            return limits + ([(start, len(words))] if start < len(words) else [])

        left, right = blocks(old), blocks(new)
        coarse = difflib.SequenceMatcher(None, [tuple(old[a:b]) for a, b in left], [tuple(new[a:b]) for a, b in right], autojunk=False)
        result: list[tuple[str, int, int, int, int]] = []
        for tag, a0, a1, b0, b1 in coarse.get_opcodes():
            start_a, end_a = (left[a0][0] if a0 < len(left) else len(old)), (left[a1 - 1][1] if a1 > a0 else (left[a0][0] if a0 < len(left) else len(old)))
            start_b, end_b = (right[b0][0] if b0 < len(right) else len(new)), (right[b1 - 1][1] if b1 > b0 else (right[b0][0] if b0 < len(right) else len(new)))
            if tag != "replace" or (end_a - start_a) * (end_b - start_b) > 4_000_000:
                result.append((tag, start_a, end_a, start_b, end_b))
                continue
            fine = difflib.SequenceMatcher(None, old[start_a:end_a], new[start_b:end_b], autojunk=False)
            result.extend((kind, start_a + i0, start_a + i1, start_b + j0, start_b + j1) for kind, i0, i1, j0, j1 in fine.get_opcodes())
        return result

    @staticmethod
    def _align(old_count: int, new_count: int, pairs: dict[int, dict[int, int]]) -> list[tuple[Optional[int], Optional[int]]]:
        """Empareja páginas en orden, con preferencia por las que comparten más texto."""
        layout: list[tuple[Optional[int], Optional[int]]] = []
        partners: dict[int, int] = {}
        following = 0
        for page in range(new_count):
            votes = {old: count for old, count in pairs.get(page, {}).items() if old >= following}
            if votes:
                partners[page] = max(votes, key=lambda old: (votes[old], -old))
                following = partners[page] + 1
        old_page = new_page = 0
        for anchor_new, anchor_old in [*sorted(partners.items()), (new_count, old_count)]:
            while old_page < anchor_old and new_page < anchor_new:
                layout.append((old_page, new_page))
                old_page, new_page = old_page + 1, new_page + 1
            layout.extend((index, None) for index in range(old_page, anchor_old))
            layout.extend((None, index) for index in range(new_page, anchor_new))
            if anchor_new < new_count:
                layout.append((anchor_old, anchor_new))
            old_page, new_page = anchor_old + 1, anchor_new + 1
        return layout

    @staticmethod
    def _visual_differences(old: fitz.Page, new: fitz.Page, old_marks: list[fitz.Rect], new_marks: list[fitz.Rect]) -> list[fitz.Rect]:
        """Detecta cambios de imagen o dibujo. Si cambió el texto, no se puede separar un desplazamiento de un cambio."""
        if old_marks or new_marks or abs(old.rect.width - new.rect.width) > 1 or abs(old.rect.height - new.rect.height) > 1:
            return []
        zoom = 0.75
        images = []
        for page in (old, new):
            pixels = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, colorspace=fitz.csGRAY)
            images.append(Image.frombytes("L", (pixels.width, pixels.height), pixels.samples))
        if images[0].size != images[1].size:
            return []
        difference = ImageChops.difference(*images).point(lambda value: 255 if value > 48 else 0)
        # Cada celda agrupa cambios cercanos; un píxel suelto es ruido del suavizado.
        cell = 12
        columns, rows = -(-difference.width // cell), -(-difference.height // cell)
        dense = {
            (x, y) for y in range(rows) for x in range(columns)
            if difference.crop((x * cell, y * cell, (x + 1) * cell, (y + 1) * cell)).histogram()[255] >= 4
        }
        boxes = []
        while dense:
            pending, group = [dense.pop()], []
            while pending:
                x, y = pending.pop()
                group.append((x, y))
                for near in ((x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                    if near in dense:
                        dense.remove(near)
                        pending.append(near)
            boxes.append(fitz.Rect(min(x for x, _ in group), min(y for _, y in group), max(x for x, _ in group) + 1, max(y for _, y in group) + 1) * (cell / zoom))
        return boxes

    @staticmethod
    def _facing_page(report: fitz.Document, old: fitz.Document, new: fitz.Document, left: Optional[int], right: Optional[int], old_marks: dict[int, list[fitz.Rect]], new_marks: dict[int, list[fitz.Rect]]) -> None:
        half, gap, top = 400.0, 12.0, 30.0
        sizes = [document[number].rect if number is not None else None for document, number in ((old, left), (new, right))]
        scales = [half / size.width if size else 0 for size in sizes]
        height = max(size.height * scale for size, scale in zip(sizes, scales) if size)
        page = report.new_page(width=2 * half + 3 * gap, height=height + top + gap)
        for side, (document, number, marks, color, label) in enumerate(((old, left, old_marks, _REMOVED, "Antes"), (new, right, new_marks, _ADDED, "Después"))):
            x = gap + side * (half + gap)
            caption = f"{label} · página {number + 1}" if number is not None else f"{label} · sin página equivalente"
            page.insert_text((x, 19), caption, fontsize=10, fontname="hebo", color=color)
            if number is None:
                continue
            size, scale = sizes[side], scales[side]
            frame = fitz.Rect(x, top, x + half, top + size.height * scale)
            if document[number].get_contents():
                # show_pdf_page no admite páginas giradas: se inserta derecha y se gira el resultado.
                shown = document[number]
                rotation = shown.rotation
                shown.set_rotation(0)
                page.show_pdf_page(frame, document, number, rotate=-rotation)
                shown.set_rotation(rotation)
            page.draw_rect(frame, color=(0.8, 0.84, 0.86), width=0.7)
            for box in marks.get(number, []):
                page.draw_rect(fitz.Rect(box) * fitz.Matrix(scale, scale) + (x, top, x, top), color=None, fill=color, fill_opacity=0.28)

    @staticmethod
    def _summary_page(report: fitz.Document, before: Path, after: Path, summary: dict[str, Any]) -> None:
        def lines() -> list[tuple[str, float, tuple[float, float, float], str]]:
            content = [
                ("Comparación de documentos", 20, _INK, "hebo"),
                (f"Antes: {before.name}", 11, _REMOVED, "helv"), (f"Después: {after.name}", 11, _ADDED, "helv"), ("", 6, _INK, "helv"),
            ]
            if summary["identical"]:
                return [*content, ("No se encontraron diferencias.", 13, _INK, "hebo")]
            content.append((f"{summary['modified']} textos modificados, {summary['added']} añadidos y {summary['removed']} eliminados. {summary['visual_pages']} páginas con cambios visuales.", 11, _INK, "helv"))
            for key, title in (("removed_pages", "Páginas eliminadas"), ("added_pages", "Páginas añadidas")):
                if summary[key]:
                    content.append((f"{title}: {', '.join(map(str, summary[key]))}", 11, _INK, "helv"))
            content.append(("", 6, _INK, "helv"))
            names = {"modified": "Modificado", "added": "Añadido", "removed": "Eliminado", "visual": "Cambio visual"}
            for change in summary["differences"][:40]:
                content.append((f"{names[change['type']]} · página {change['page_after'] or change['page_before']}", 10, _INK, "hebo"))
                if change["before"]:
                    content.append((f"– {change['before']}", 10, _REMOVED, "helv"))
                if change["after"]:
                    content.append((f"+ {change['after']}", 10, _ADDED, "helv"))
            if summary["changes"] > 40:
                content.append((f"Y {summary['changes'] - 40} cambios más, marcados en las páginas siguientes.", 10, _INK, "helv"))
            return content

        fonts = {"helv": fitz.Font("helv"), "hebo": fitz.Font("hebo")}
        width, height, margin = 836.0, 591.0, 48.0
        number, y = 0, margin
        page = report.new_page(0, width=width, height=height)
        writer_colors: list[tuple[fitz.TextWriter, tuple[float, float, float]]] = []

        def flush() -> None:
            for writer, color in writer_colors:
                writer.write_text(page, color=color)
            writer_colors.clear()

        for text, size, color, face in lines():
            font = fonts[face]
            rows, current = [], ""
            for word in text.split(" "):
                attempt = f"{current} {word}".strip()
                if current and font.text_length(attempt, size) > width - 2 * margin:
                    rows.append(current)
                    current = word
                else:
                    current = attempt
            for row in [*rows, current]:
                y += size * 1.45
                if y > height - margin:
                    flush()
                    number += 1
                    page = report.new_page(number, width=width, height=height)
                    y = margin + size
                if row:
                    writer = fitz.TextWriter(page.rect)
                    writer.append((margin, y), row, font=font, fontsize=size)
                    writer_colors.append((writer, color))
        flush()
