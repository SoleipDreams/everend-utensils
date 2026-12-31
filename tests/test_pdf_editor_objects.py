"""Redaction safety, existing images and object geometry in the PDF editor export."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from src.processors.pdf_editor_processor import PDFEditorProcessor


def _png(color: str, size: tuple[int, int] = (100, 60), corner: str | None = None) -> bytes:
    image = Image.new("RGB", size, color)
    if corner:
        ImageDraw.Draw(image).rectangle((0, 0, size[0] // 2 - 1, size[1] // 2 - 1), fill=corner)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _bounds(rect) -> dict:
    rect = pymupdf.Rect(rect)
    return {"x": rect.x0, "y": rect.y0, "width": rect.width, "height": rect.height}


def _object(kind: str, rect, payload: dict | None = None, style: dict | None = None, **extra) -> dict:
    return {"id": kind, "page_id": "source-0", "type": kind, "bounds": _bounds(rect), "rotation": 0, "z_index": 1,
            "style": style or {}, "payload": payload or {}, **extra}


class EditorObjectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="everend-editor-objects-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.pdf"

    def _save(self, draw) -> None:
        with pymupdf.open() as document:
            page = document.new_page(width=400, height=500)
            draw(page)
            document.save(self.source)

    def _export(self, objects: list[dict], page: dict | None = None, optimize: bool = True, operations: dict | None = None, fallback: bool = False) -> pymupdf.Document:
        processor = PDFEditorProcessor()
        inspection = processor.inspect(self.source)
        manifest = {
            "schema_version": 1,
            "source": {"path": str(self.source), "fingerprint": inspection["fingerprint"]},
            "pages": [{**item, "kind": "source", "source_path": str(self.source), **(page or {})} for item in inspection["pages"]],
            "objects": objects,
            "document_operations": operations or {},
            "export_options": {"optimize": optimize, "allow_font_fallback": fallback},
        }
        self.exports = getattr(self, "exports", 0) + 1
        output = self.root / f"output-{self.exports}.pdf"
        processor.export(self.source, output, manifest)
        document = pymupdf.open(output)
        self.addCleanup(lambda: document.is_closed or document.close())
        return document

    @staticmethod
    def _pixel(document: pymupdf.Document, x: float, y: float, page: int = 0) -> tuple[int, ...]:
        return document[page].get_pixmap(alpha=False).pixel(int(x), int(y))

    def _stored_colors(self, document: pymupdf.Document) -> set[tuple[int, ...]]:
        """Every colour in any image object of the file, whether or not a page still draws it."""
        colors: set[tuple[int, ...]] = set()
        for xref in range(1, document.xref_length()):
            if document.xref_is_image(xref):
                with Image.open(io.BytesIO(pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(document, xref)).tobytes("png"))) as image:
                    colors.update(color for _, color in image.convert("RGB").getcolors(100000))
        return colors

    def _raw(self, document: pymupdf.Document) -> str:
        parts = []
        for xref in range(1, document.xref_length()):
            parts.append(document.xref_object(xref))
            if document.xref_is_stream(xref):
                parts.append((document.xref_stream(xref) or b"").decode("latin1"))
        return "\n".join(parts)

    def test_redaction_removes_text_pixels_vectors_annotations_and_fields(self):
        def draw(page):
            page.insert_image(pymupdf.Rect(50, 50, 150, 110), stream=_png("white", corner="red"))
            page.insert_text((60, 75), "SECRET")
            page.insert_text((60, 300), "PUBLIC")
            page.draw_rect(pymupdf.Rect(55, 55, 70, 70), color=(0, 0, 1), fill=(0, 0, 1))
            page.add_text_annot((60, 60), "HIDDENNOTE")
            widget = pymupdf.Widget()
            widget.rect, widget.field_name, widget.field_type = pymupdf.Rect(60, 60, 95, 75), "id", pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_value = "HIDDENFIELD"
            page.add_widget(widget)
        self._save(draw)
        for optimize in (True, False):
            with self.subTest(optimize=optimize):
                document = self._export([_object("redaction", (45, 45, 160, 115), style={"fill": "#000000"})], optimize=optimize)
                self.assertEqual(document[0].get_text().split(), ["PUBLIC"])
                self.assertEqual(self._pixel(document, 60, 60), (0, 0, 0))
                self.assertNotIn((255, 0, 0), self._stored_colors(document))
                self.assertFalse([item for item in document[0].get_drawings() if item.get("fill") == (0, 0, 1)])
                raw = self._raw(document)
                self.assertNotIn("HIDDENNOTE", raw)
                self.assertNotIn("HIDDENFIELD", raw)

    def test_partial_redaction_keeps_the_rest_of_the_image(self):
        self._save(lambda page: page.insert_image(pymupdf.Rect(50, 50, 150, 110), stream=_png("lime", corner="red")))
        document = self._export([_object("redaction", (50, 50, 101, 81), style={"fill": "#000000"})])
        self.assertNotIn((255, 0, 0), self._stored_colors(document))
        self.assertEqual(self._pixel(document, 140, 100), (0, 255, 0))

    def test_text_edit_leaves_the_image_below_untouched(self):
        def draw(page):
            page.insert_image(pymupdf.Rect(50, 50, 150, 110), stream=_png("yellow"))
            page.insert_text((60, 85), "Original")
        self._save(draw)
        bounds = PDFEditorProcessor().inspect(self.source)["pages"][0]["text_blocks"][0]["bounds"]
        document = self._export([_object("edit_text", (bounds["x"], bounds["y"], 140, 95), {"text": "Nuevo", "original_text": "Original", "original_bounds": [bounds]})])
        self.assertEqual(document[0].get_text().strip(), "Nuevo")
        self.assertEqual(self._pixel(document, 55, 80), (255, 255, 0))

    def test_redaction_over_an_edited_paragraph_removes_the_rewritten_text(self):
        self._save(lambda page: page.insert_text((60, 85), "Original secret"))
        bounds = PDFEditorProcessor().inspect(self.source)["pages"][0]["text_blocks"][0]["bounds"]
        edit = _object("edit_text", (bounds["x"], bounds["y"], 250, 95), {"text": "Edited secret", "original_text": "Original secret", "original_bounds": [bounds]}, z_index=2)
        document = self._export([_object("redaction", (50, 60, 260, 100)), edit, _object("text", (55, 65, 200, 95), {"text": "Etiqueta"}, z_index=3)])
        self.assertEqual(document[0].get_text().strip(), "Etiqueta")

    def test_existing_image_can_be_deleted_moved_and_replaced(self):
        original, other = pymupdf.Rect(50, 50, 150, 110), pymupdf.Rect(50, 200, 150, 260)

        def draw(page):
            page.insert_text((60, 85), "Encima")
            xref = page.insert_image(original, stream=_png("blue", corner="red"))
            page.insert_image(other, xref=xref)
        self._save(draw)
        target = {"original_bounds": _bounds(original)}

        deleted = self._export([_object("edit_image", original, {**target, "action": "delete"})])
        self.assertEqual(self._pixel(deleted, 140, 100), (255, 255, 255))
        self.assertEqual(self._pixel(deleted, 140, 250), (0, 0, 255), "the second copy must stay")
        self.assertIn("Encima", deleted[0].get_text())
        deleted.close()

        moved = self._export([_object("edit_image", (200, 300, 300, 360), {**target, "action": "move"})])
        self.assertEqual(self._pixel(moved, 60, 60), (255, 255, 255))
        self.assertEqual(self._pixel(moved, 210, 310), (255, 0, 0))
        self.assertEqual(self._pixel(moved, 290, 350), (0, 0, 255))
        moved.close()

        replacement = self.root / "new.png"
        replacement.write_bytes(_png("lime"))
        replaced = self._export([_object("edit_image", original, {**target, "action": "replace", "path": str(replacement)})])
        self.assertEqual(self._pixel(replaced, 100, 80), (0, 255, 0))
        replaced.close()

    def test_deleting_the_only_use_removes_the_image_from_the_file(self):
        self._save(lambda page: page.insert_image(pymupdf.Rect(50, 50, 150, 110), stream=_png("red")))
        document = self._export([_object("edit_image", (50, 50, 150, 110), {"original_bounds": _bounds((50, 50, 150, 110)), "action": "delete"})], optimize=False)
        self.assertNotIn((255, 0, 0), self._stored_colors(document))

    def test_moving_a_turned_image_keeps_its_orientation(self):
        original = pymupdf.Rect(50, 50, 110, 150)
        self._save(lambda page: page.insert_image(original, stream=_png("blue", corner="red"), rotate=90))
        with pymupdf.open(self.source) as before:
            corners = [self._pixel(before, 60 + dx, 60 + dy) for dx in (0, 40) for dy in (0, 80)]
        document = self._export([_object("edit_image", (210, 50, 270, 150), {"original_bounds": _bounds(original), "action": "move"})])
        self.assertEqual([self._pixel(document, 220 + dx, 60 + dy) for dx in (0, 40) for dy in (0, 80)], corners)

    def test_nested_image_is_deleted_without_touching_text(self):
        with pymupdf.open() as inner, pymupdf.open() as outer:
            inner.new_page(width=400, height=500).insert_image(pymupdf.Rect(50, 50, 150, 110), stream=_png("red"))
            page = outer.new_page(width=400, height=500)
            page.show_pdf_page(page.rect, inner, 0)
            page.insert_text((60, 85), "Encima")
            outer.save(self.source)
        document = self._export([_object("edit_image", (50, 50, 150, 110), {"original_bounds": _bounds((50, 50, 150, 110)), "action": "delete"})])
        self.assertEqual(self._pixel(document, 140, 100), (255, 255, 255))
        self.assertIn("Encima", document[0].get_text())

    def test_rotation_turns_clockwise_for_images_shapes_and_text(self):
        self._save(lambda page: None)
        asset = self.root / "asset.png"
        asset.write_bytes(_png("blue", corner="red"))
        document = self._export([
            _object("image", (100, 100, 200, 160), {"path": str(asset)}, rotation=90),
            _object("shape", (250, 100, 350, 160), {"shape": "line"}, {"color": "#ff0000", "stroke_width": 6}, rotation=45),
            _object("text", (100, 300, 200, 330), {"text": "Girado"}, {"font_size": 12}, rotation=90),
        ])
        # The red corner starts top left, so a clockwise quarter turn leaves it top right.
        self.assertEqual(self._pixel(document, 170, 90), (255, 0, 0))
        self.assertEqual(self._pixel(document, 130, 90), (0, 0, 255))
        # Line at 31 degrees plus 45 clockwise points mostly downwards.
        self.assertEqual(self._pixel(document, 306, 154), (255, 0, 0))
        direction = document[0].get_text("dict", flags=0)["blocks"][0]["lines"][0]["dir"]
        self.assertAlmostEqual(direction[1], 1, places=2)

    def test_ink_follows_its_moved_and_resized_box(self):
        self._save(lambda page: None)
        payload = {"points": [[50, 50], [150, 100]], "original_bounds": _bounds((50, 50, 150, 100))}
        document = self._export([_object("ink", (200, 200, 400, 300), payload, {"color": "#ff0000", "stroke_width": 6})])
        self.assertEqual(self._pixel(document, 300, 250), (255, 0, 0))
        self.assertEqual(self._pixel(document, 100, 75), (255, 255, 255))
        self.assertNotIn("lineJoin", self._raw(document), "PyMuPDF writes an invalid operator for that option")

    def test_highlight_uses_one_quad_per_line(self):
        self._save(lambda page: None)
        payload = {"rects": [_bounds((50, 50, 150, 60)), _bounds((50, 70, 100, 80))], "original_bounds": _bounds((50, 50, 150, 80))}
        document = self._export([_object("highlight", (50, 50, 150, 80), payload, {"color": "#ffe500"})])
        page = document[0]
        self.assertEqual([len(annot.vertices) for annot in page.annots()], [8])

    def test_crop_does_not_shift_objects(self):
        self._save(lambda page: None)
        document = self._export(
            [_object("shape", (200, 200, 220, 220), {"shape": "rectangle"}, {"color": "#ff0000", "fill": "#ff0000", "filled": True})],
            page={"crop": _bounds((100, 100, 300, 300))},
        )
        self.assertEqual((document[0].rect.width, document[0].rect.height), (200, 200))
        self.assertEqual(self._pixel(document, 110, 110), (255, 0, 0))

    def test_header_is_on_top_of_a_turned_page(self):
        self._save(lambda page: page.set_rotation(90))
        document = self._export([], operations={"header": "Cabecera", "watermark": "MARCA MUY LARGA QUE NO CABE EN UNA LINEA"})
        page = document[0]
        header = page.search_for("Cabecera")[0] * page.rotation_matrix
        self.assertLess(header.y1, 50)
        self.assertAlmostEqual((header.x0 + header.x1) / 2, page.rect.width / 2, delta=3)
        self.assertIn("MARCA MUY LARGA", page.get_text())

    def _edit_lines(self, lines: list[tuple[float, str]], old: str, new: str, move: float = 0, **kwargs) -> list[tuple[float, str]]:
        """Replace a word in Helvetica 11 lines and return the baselines read from the exported file."""
        self._save(lambda page: [page.insert_text((72, y), text, fontsize=11) for y, text in lines])
        blocks = PDFEditorProcessor().inspect(self.source)["pages"][0]["text_blocks"]
        original = [{**block, "text": (" " if index else "") + block["text"]} for index, block in enumerate(blocks)]
        runs = [{**run, "text": run["text"].replace(old, new)} for run in original]
        union = pymupdf.Rect()
        for block in blocks:
            box = block["bounds"]
            union |= pymupdf.Rect(box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"])
        payload = {
            "text": "".join(run["text"] for run in runs), "original_text": "".join(run["text"] for run in original),
            "runs": runs, "original_runs": original, "original_bounds": [block["bounds"] for block in blocks],
        }
        rect = (union.x0, union.y0 + move, union.x1 + 4, union.y1 + move)
        document = self._export([_object("edit_text", rect, payload)], fallback=True)
        found: dict[float, str] = {}
        for block in document[0].get_text("dict", flags=0)["blocks"]:
            for line in block["lines"]:
                for span in line["spans"]:
                    y = round(span["origin"][1], 2)
                    found[y] = found.get(y, "") + span["text"].replace("\u00a0", " ")
        return sorted(found.items())

    def test_edited_single_line_keeps_its_baseline(self):
        result = self._edit_lines([(110, "Total del mes: 1500 euros")], "1500", "1800")
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0][0], 110, delta=0.5)
        self.assertIn("1800", result[0][1])
        moved = self._edit_lines([(110, "Total del mes: 1500 euros")], "1500", "1800", move=40)
        self.assertAlmostEqual(moved[0][0], 150, delta=0.5)

    def test_edited_two_lines_keep_baselines_and_spacing(self):
        for second in (124, 128):
            with self.subTest(spacing=second - 110):
                result = self._edit_lines([(110, "El contrato vence el lunes y se debe"), (second, "renovar antes del viernes")], "lunes", "jueves")
                self.assertEqual(len(result), 2)
                self.assertAlmostEqual(result[0][0], 110, delta=0.5)
                self.assertAlmostEqual(result[1][0], second, delta=0.5)

    def test_restyled_text_is_exported_and_overflow_grows(self):
        self._save(lambda page: page.insert_text((60, 85), "Original"))
        block = PDFEditorProcessor().inspect(self.source)["pages"][0]["text_blocks"][0]
        run = {"text": "Original", "font": "Helvetica", "size": 11, "color": 0, "flags": 0}
        payload = {"text": "Original", "original_text": "Original", "original_bounds": [block["bounds"]], "original_runs": [run], "runs": [{**run, "color": 0xFF0000}]}
        manifest_objects = [
            _object("edit_text", (60, 70, 200, 100), payload),
            _object("text", (60, 200, 120, 210), {"text": "Texto que ocupa varias líneas → fin"}, {"font_size": 14}),
            _object("stamp", (200, 200, 260, 220), {"text": "CONFIDENCIAL", "border": True}, {"font_size": 30}),
        ]
        processor = PDFEditorProcessor()
        inspection = processor.inspect(self.source)
        output = self.root / "styled.pdf"
        processor.export(self.source, output, {
            "schema_version": 1, "source": {"fingerprint": inspection["fingerprint"]}, "objects": manifest_objects,
            "pages": [{"id": "source-0", "kind": "source", "source_index": 0}], "export_options": {"allow_font_fallback": True},
        })
        with pymupdf.open(output) as document:
            spans = [span for part in document[0].get_text("dict", flags=0)["blocks"] for line in part["lines"] for span in line["spans"]]
            self.assertEqual(next(span["color"] for span in spans if "Original" in span["text"]), 0xFF0000)
            text = document[0].get_text()
            self.assertIn("→ fin", text.replace("\n", " "))
            self.assertIn("CONFIDENCIAL", text)


if __name__ == "__main__":
    unittest.main()
