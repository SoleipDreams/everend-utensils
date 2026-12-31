"""Regression coverage for editable paragraphs with embedded fonts."""
from __future__ import annotations
import os
import tempfile
import unittest
from pathlib import Path
import pymupdf as fitz
from src.processors.pdf_editor_processor import PDFEditorProcessor


def _font_path(bold: bool, italic: bool = False) -> Path | None:
    windows_name = "arialbi.ttf" if bold and italic else "arialbd.ttf" if bold else "ariali.ttf" if italic else "arial.ttf"
    linux_name = "DejaVuSans-BoldOblique.ttf" if bold and italic else "DejaVuSans-Bold.ttf" if bold else "DejaVuSans-Oblique.ttf" if italic else "DejaVuSans.ttf"
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / windows_name
    linux = Path("/usr/share/fonts/truetype/dejavu") / linux_name
    return next((path for path in (windows, linux) if path.is_file()), None)


class RichPdfTextTests(unittest.TestCase):
    def setUp(self):
        normal, bold, italic = _font_path(False), _font_path(True), _font_path(False, True)
        if not normal or not bold or not italic:
            self.skipTest("Regular, bold and italic system TrueType fonts are needed for this fixture")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.pdf"
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_font(fontname="plainfont", fontfile=str(normal))
        page.insert_font(fontname="boldfont", fontfile=str(bold))
        page.insert_font(fontname="italicfont", fontfile=str(italic))
        page.insert_text((72, 72), "Regular ", fontname="plainfont", fontsize=11)
        page.insert_text((112, 72), "bold part", fontname="boldfont", fontsize=11, color=(1, 0, 0))
        page.insert_text((72, 85), "continuation text", fontname="italicfont", fontsize=11)
        page.insert_text((72, 115), "KEEP NEIGHBOR", fontname="plainfont", fontsize=11)
        page.draw_line((65, 70), (230, 70), color=(0, 0, 0), width=0.5)
        pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 4, 4), 0)
        pixels.clear_with(60)
        page.insert_image(fitz.Rect(250, 60, 270, 80), stream=pixels.tobytes("png"))
        pdf.save(self.source)
        pdf.close()
        self.processor = PDFEditorProcessor()
        self.inspection = self.processor.inspect(self.source)
        self.page = self.inspection["pages"][0]
        first = self.page["text_blocks"][0]
        self.spans = [s for s in self.page["text_blocks"] if s["paragraph_id"] == first["paragraph_id"]]
        self.assertGreaterEqual(len(self.spans), 3)
        self.assertTrue(all(s.get("font_xref") for s in self.spans))
        x = min(s["bounds"]["x"] for s in self.spans)
        y = min(s["bounds"]["y"] for s in self.spans)
        right = max(s["bounds"]["x"] + s["bounds"]["width"] for s in self.spans)
        bottom = max(s["bounds"]["y"] + s["bounds"]["height"] for s in self.spans)
        self.runs = []
        for index, span in enumerate(self.spans):
            line_break = index and abs(span["bounds"]["y"] - self.spans[index - 1]["bounds"]["y"]) > 5
            self.runs.append({**span, "text": (" " if line_break else "") + span["text"]})
        self.obj = {"id": "rich", "page_id": self.page["id"], "type": "edit_text", "bounds": {"x": x, "y": y, "width": max(200, right-x), "height": bottom-y}, "style": {},
                    "payload": {"text": "".join(r["text"] for r in self.runs), "original_text": "original", "runs": self.runs, "original_runs": self.runs, "original_bounds": [s["bounds"] for s in self.spans]}}
        self.manifest = {"schema_version": 1, "source": {"path": str(self.source), "fingerprint": self.inspection["fingerprint"]},
                         "pages": [{**self.page, "kind": "source", "source_path": str(self.source)}], "objects": [self.obj], "document_operations": {}, "export_options": {}}

    def test_extracts_only_fonts_referenced_by_requested_page(self):
        import base64
        xrefs = sorted({span["font_xref"] for span in self.spans})
        fonts = self.processor.extract_fonts(self.source, 0, xrefs)
        self.assertEqual({font["xref"] for font in fonts}, set(xrefs))
        self.assertTrue(all(base64.b64decode(font["data"]) for font in fonts))
        with self.assertRaisesRegex(ValueError, "no pertenece"):
            self.processor.extract_fonts(self.source, 0, [999999])
        with self.assertRaisesRegex(ValueError, "no existe"):
            self.processor.extract_fonts(self.source, 99, xrefs)

    def test_font_bridge_returns_local_font_data_and_rejects_other_references(self):
        from src.bridge.cli import BridgeServer

        server = BridgeServer.__new__(BridgeServer)
        events = []
        server.emit = events.append
        xref = self.spans[0]["font_xref"]
        server.handle({"id": "font-test", "command": "extract_pdf_fonts", "input_file": str(self.source), "page_index": 0, "xrefs": [xref]})
        self.assertTrue(events[-1]["ok"])
        self.assertEqual(events[-1]["fonts"][0]["xref"], xref)
        server.handle({"id": "font-test-invalid", "command": "extract_pdf_fonts", "input_file": str(self.source), "page_index": 0, "xrefs": [999999]})
        self.assertFalse(events[-1]["ok"])
        self.assertEqual(events[-1]["type"], "error")

    def test_font_extraction_respects_pdf_password(self):
        encrypted = self.root / "protected.pdf"
        with fitz.open(self.source) as source:
            source.save(encrypted, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="session")
        with self.assertRaises(PermissionError):
            self.processor.extract_fonts(encrypted, 0, [self.spans[0]["font_xref"]], "wrong")
        inspection = self.processor.inspect(encrypted, "session")
        xref = inspection["pages"][0]["text_blocks"][0]["font_xref"]
        self.assertEqual(self.processor.extract_fonts(encrypted, 0, [xref], "session")[0]["xref"], xref)

    def test_export_preserves_mixed_fonts_and_neighbor(self):
        self.runs[0]["text"] = self.runs[0]["text"].replace("Regular", "Short")
        self.obj["payload"]["text"] = "".join(r["text"] for r in self.runs)
        output = self.root / "edited.pdf"
        self.processor.export(self.source, output, self.manifest)
        with fitz.open(output) as result:
            text = result[0].get_text().replace("\u00a0", " ")
            self.assertIn("Short", text)
            self.assertIn("bold part", text)
            self.assertIn("continuation text", text)
            self.assertIn("KEEP NEIGHBOR", text)
            spans = [s for b in result[0].get_text("dict")["blocks"] if b["type"] == 0 for line in b["lines"] for s in line["spans"]]
            self.assertTrue(any("bold" in s["text"] and s["flags"] & 16 and s["color"] == 0xFF0000 for s in spans))
            self.assertTrue(any("Short" in s["text"] and not s["flags"] & 16 and abs(s["size"] - 11) < 0.1 for s in spans))
            self.assertTrue(any("continuation" in s["text"] and s["flags"] & 2 and abs(s["size"] - 11) < 0.1 for s in spans))
            self.assertEqual(len(result[0].get_images()), 1)
            self.assertGreaterEqual(len(result[0].get_drawings()), 1)

    def test_table_border_separates_adjacent_rows(self):
        source = self.root / "table.pdf"
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "First cell", fontsize=11)
        page.insert_text((72, 85), "Second cell", fontsize=11)
        page.draw_line((65, 76), (200, 76), color=(0, 0, 0), width=0.5)
        document.save(source)
        document.close()
        spans = self.processor.inspect(source)["pages"][0]["text_blocks"]
        first = next(s for s in spans if "First cell" in s["text"])
        second = next(s for s in spans if "Second cell" in s["text"])
        self.assertNotEqual(first["paragraph_id"], second["paragraph_id"])

    def test_vertical_border_separates_cells_even_when_pdf_merges_text_into_one_span(self):
        source = self.root / "columns.pdf"
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Left", fontsize=11)
        width = fitz.get_text_length("Left", fontname="helv", fontsize=11)
        page.insert_text((72 + width + 2, 72), "Right", fontsize=11)
        page.draw_line((72 + width + 1, 58), (72 + width + 1, 80), color=(0, 0, 0), width=0.5)
        document.save(source)
        document.close()
        inspection = self.processor.inspect(source)
        page_info = inspection["pages"][0]
        spans = page_info["text_blocks"]
        left = next(span for span in spans if "Left" in span["text"])
        right = next(span for span in spans if "Right" in span["text"])
        self.assertNotEqual(left["paragraph_id"], right["paragraph_id"])
        self.assertNotIn("Right", left["text"])
        self.assertNotIn("Left", right["text"])
        obj = {"id": "cell", "page_id": page_info["id"], "type": "edit_text", "bounds": {**left["bounds"], "width": 40, "height": 22}, "style": {"font_name": "helv", "font_size": 11},
               "payload": {"text": "New", "original_text": left["text"], "original_bounds": [left["bounds"]]}}
        manifest = {"schema_version": 1, "source": {"path": str(source), "fingerprint": inspection["fingerprint"]}, "pages": [{**page_info, "kind": "source", "source_path": str(source)}], "objects": [obj], "document_operations": {}, "export_options": {}}
        output = self.root / "columns-edited.pdf"
        self.processor.export(source, output, manifest)
        with fitz.open(output) as result:
            self.assertIn("New", result[0].get_text())
            self.assertIn("Right", result[0].get_text())
            self.assertGreaterEqual(len(result[0].get_drawings()), 1)

    def test_vertical_border_preserves_synthetic_spaces_inside_each_cell(self):
        source = self.root / "columns-spaces.pdf"
        document = fitz.open()
        page = document.new_page()
        first_width = fitz.get_text_length("Left", fontname="helv", fontsize=11)
        second_width = fitz.get_text_length("Part", fontname="helv", fontsize=11)
        page.insert_text((72, 72), "Left", fontsize=11)
        page.insert_text((72 + first_width + 2, 72), "Part", fontsize=11)
        border = 72 + first_width + 2 + second_width + 1
        page.insert_text((border + 1, 72), "Right", fontsize=11)
        page.draw_line((border, 58), (border, 80), color=(0, 0, 0), width=0.5)
        document.save(source)
        document.close()
        spans = self.processor.inspect(source)["pages"][0]["text_blocks"]
        left = next(span for span in spans if "Left" in span["text"])
        right = next(span for span in spans if "Right" in span["text"])
        self.assertIn("Left Part", left["text"])
        self.assertNotEqual(left["paragraph_id"], right["paragraph_id"])

    def test_selecting_without_editing_preserves_rendering(self):
        self.obj["payload"]["original_text"] = self.obj["payload"]["text"]
        output = self.root / "unchanged.pdf"
        self.processor.export(self.source, output, self.manifest)
        with fitz.open(self.source) as original, fitz.open(output) as result:
            self.assertEqual(original[0].get_pixmap(alpha=False).samples, result[0].get_pixmap(alpha=False).samples)

    def test_rich_edit_on_rotated_page_uses_source_coordinates(self):
        self.runs[0]["text"] = self.runs[0]["text"].replace("Regular", "Short")
        self.obj["payload"]["text"] = "".join(r["text"] for r in self.runs)
        self.manifest["pages"][0]["rotation"] = 90
        output = self.root / "rotated.pdf"
        self.processor.export(self.source, output, self.manifest)
        with fitz.open(output) as result:
            self.assertEqual(result[0].rotation, 90)
            self.assertIn("Short", result[0].get_text())
            self.assertIn("KEEP NEIGHBOR", result[0].get_text().replace("\u00a0", " "))
            span = next(s for b in result[0].get_text("dict")["blocks"] if b["type"] == 0 for line in b["lines"] for s in line["spans"] if "Short" in s["text"])
            self.assertAlmostEqual(span["bbox"][0], self.obj["bounds"]["x"], delta=2)
            self.assertAlmostEqual(span["bbox"][1], self.obj["bounds"]["y"], delta=2)

    def test_substitution_can_be_forbidden(self):
        self.runs[0]["font_xref"] = None
        self.manifest["export_options"]["allow_font_fallback"] = False
        output = self.root / "fallback.pdf"
        with self.assertRaisesRegex(ValueError, "Permitir fuente alternativa"):
            self.processor.export(self.source, output, self.manifest)
        self.assertFalse(output.exists())
        self.manifest["export_options"]["allow_font_fallback"] = True
        self.processor.export(self.source, output, self.manifest)
        with fitz.open(output) as result:
            self.assertIn("Regular", result[0].get_text())

    def test_standard_fonts_need_no_opt_in(self):
        source, output = self.root / "standard.pdf", self.root / "standard-out.pdf"
        with fitz.open() as document:
            document.new_page().insert_text((72, 72), "Precio 100", fontname="tibo", fontsize=12)
            document.save(source)
        inspection = self.processor.inspect(source)
        page = inspection["pages"][0]
        block = page["text_blocks"][0]
        run = {key: block[key] for key in ("text", "font", "font_xref", "size", "color", "flags", "origin")}
        manifest = {**self.manifest, "source": {"path": str(source), "fingerprint": inspection["fingerprint"]},
                    "pages": [{**page, "kind": "source", "source_path": str(source)}],
                    "objects": [{"id": "o", "page_id": page["id"], "type": "edit_text", "bounds": {**block["bounds"], "width": 300}, "z_index": 1, "style": {},
                                 "payload": {"text": "Precio 250 €", "original_text": block["text"], "runs": [{**run, "text": "Precio 250 €"}], "original_runs": [run], "original_bounds": [block["bounds"]]}}]}
        self.processor.export(source, output, manifest)
        with fitz.open(output) as result:
            span = next(s for b in result[0].get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"] if "250" in s["text"])
            self.assertRegex(span["font"], "NimbusRoman-Bold|Times-Bold")

    def test_legacy_draft_with_stale_runs_keeps_edited_text(self):
        self.obj["payload"]["text"] = "Legacy change"
        self.obj["style"] = {"font_size": 11, "font_name": "helv"}
        output = self.root / "legacy.pdf"
        self.processor.export(self.source, output, self.manifest)
        with fitz.open(output) as result:
            self.assertIn("Legacy change", result[0].get_text())
            self.assertNotIn("Regular", result[0].get_text())

    def test_missing_glyph_in_embedded_subset_is_replaced_and_reported(self):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas

        source = self.root / "subset.pdf"
        pdfmetrics.registerFont(TTFont("EverendSubsetFixture", str(_font_path(False))))
        canvas = Canvas(str(source))
        canvas.setFont("EverendSubsetFixture", 11)
        canvas.drawString(72, 720, "ordinary text")
        canvas.save()
        inspection = self.processor.inspect(source)
        page = inspection["pages"][0]
        span = page["text_blocks"][0]
        with fitz.open(source) as original:
            font = fitz.Font(fontbuffer=original.extract_font(span["font_xref"])[3])
            self.assertFalse(font.has_glyph(ord("Ж")))
        run = {**span, "text": "ordinary Ж"}
        obj = {"id": "subset", "page_id": page["id"], "type": "edit_text", "bounds": {**span["bounds"], "width": 180, "height": 25}, "style": {},
               "payload": {"text": run["text"], "original_text": span["text"], "runs": [run], "original_runs": [span], "original_bounds": [span["bounds"]]}}
        manifest = {"schema_version": 1, "source": {"path": str(source), "fingerprint": inspection["fingerprint"]}, "pages": [{**page, "kind": "source", "source_path": str(source)}], "objects": [obj], "document_operations": {}, "export_options": {"allow_font_fallback": False}}
        output = self.root / "subset-edited.pdf"
        with self.assertRaisesRegex(ValueError, "caracteres no disponibles"):
            self.processor.export(source, output, manifest)
        self.assertFalse(output.exists())
        manifest["export_options"] = {}
        details = self.processor.export(source, output, manifest)["warning_details"]
        self.assertEqual([(item["page"], item["object_id"], item["code"], item["characters"]) for item in details], [(1, "subset", "letters_substituted", "Ж")])
        with fitz.open(output) as result:
            self.assertIn("Ж", result[0].get_text())

    def test_overflow_does_not_create_output(self):
        self.runs[0]["text"] = "very long text " * 300
        self.obj["payload"]["text"] = "".join(r["text"] for r in self.runs)
        output = self.root / "overflow.pdf"
        with self.assertRaisesRegex(ValueError, "no cabe"):
            self.processor.export(self.source, output, self.manifest)
        self.assertFalse(output.exists())


class ExampleDocumentTests(unittest.TestCase):
    def test_example_paragraphs_and_exports(self):
        directory = Path(os.environ.get("EVEREND_PDF_FIXTURES_DIR", str(Path.home() / "Downloads")))
        paths = [directory / "PDF Servicio Proveedor Heinz.pdf", directory / "PDF Servicio Proveedor Malaver.pdf"]
        if not all(path.is_file() for path in paths):
            self.skipTest("Optional user-provided PDF fixtures are unavailable")
        processor = PDFEditorProcessor()
        for source in paths:
            with self.subTest(document=source.name), tempfile.TemporaryDirectory() as temp:
                inspection = processor.inspect(source)
                page = inspection["pages"][0]
                first = next(span for span in page["text_blocks"] if "Se hace de conocimiento" in span["text"])
                parts = [span for span in page["text_blocks"] if span["paragraph_id"] == first["paragraph_id"]]
                self.assertGreaterEqual(len({round(span["bounds"]["y"]) for span in parts}), 6)
                self.assertTrue(any(span["flags"] & 16 for span in parts))
                self.assertTrue(any(not span["flags"] & 16 for span in parts))
                following = next(span for span in page["text_blocks"] if "De acuerdo con los documentos" in span["text"])
                self.assertNotEqual(following["paragraph_id"], first["paragraph_id"])
                x = min(span["bounds"]["x"] for span in parts)
                y = min(span["bounds"]["y"] for span in parts)
                right = max(span["bounds"]["x"] + span["bounds"]["width"] for span in parts)
                bottom = max(span["bounds"]["y"] + span["bounds"]["height"] for span in parts)
                runs = []
                for index, span in enumerate(parts):
                    new_line = index and abs(span["bounds"]["y"] - parts[index - 1]["bounds"]["y"]) > 5
                    runs.append({**span, "text": (" " if new_line else "") + span["text"]})
                original = "".join(run["text"] for run in runs)
                obj = {"id": "example", "page_id": page["id"], "type": "edit_text", "bounds": {"x": x, "y": y, "width": right-x, "height": bottom-y}, "style": {"align": "justify"},
                       "payload": {"text": original, "original_text": original, "runs": runs, "original_runs": [dict(run) for run in runs], "original_bounds": [span["bounds"] for span in parts]}}
                manifest = {"schema_version": 1, "source": {"path": str(source), "fingerprint": inspection["fingerprint"]},
                            "pages": [{**item, "kind": "source", "source_path": str(source)} for item in inspection["pages"]], "objects": [obj], "document_operations": {}, "export_options": {}}
                unchanged = Path(temp) / "unchanged.pdf"
                baseline = Path(temp) / "baseline.pdf"
                processor.export(source, unchanged, manifest)
                processor.export(source, baseline, {**manifest, "objects": []})
                with fitz.open(source) as before, fitz.open(unchanged) as after, fitz.open(baseline) as plain:
                    original_pixels = before[0].get_pixmap(alpha=False).samples
                    selected_pixels = after[0].get_pixmap(alpha=False).samples
                    baseline_pixels = plain[0].get_pixmap(alpha=False).samples
                    # The page copier can change antialiasing by a few RGB levels,
                    # but merely selecting text must match an unedited export exactly.
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(original_pixels, selected_pixels)), 4)
                    self.assertEqual(baseline_pixels, selected_pixels)
                runs[0]["text"] = runs[0]["text"].replace("conocimiento", "aviso")
                bold_run = next(run for run in runs if run["flags"] & 16 and "CONTRATACIÓN" in run["text"])
                bold_run["text"] = bold_run["text"].replace("CONTRATACIÓN", "CONTRATO", 1)
                obj["payload"]["text"] = "".join(run["text"] for run in runs)
                edited = Path(temp) / "edited.pdf"
                processor.export(source, edited, manifest)
                with fitz.open(source) as before, fitz.open(edited) as after:
                    text = " ".join(after[0].get_text().split())
                    self.assertIn("Se hace de aviso", text)
                    self.assertIn("De acuerdo con los documentos", text)
                    self.assertEqual(len(before[0].get_images()), len(after[0].get_images()))
                    edited_spans = [span for block in after[0].get_text("dict")["blocks"] if block["type"] == 0 for line in block["lines"] for span in line["spans"] if y-2 <= span["bbox"][1] <= bottom]
                    self.assertTrue(any("aviso" in span["text"] and not span["flags"] & 16 for span in edited_spans))
                    self.assertTrue(any("CONTRATO" in span["text"] and span["flags"] & 16 for span in edited_spans))


if __name__ == "__main__":
    unittest.main()
