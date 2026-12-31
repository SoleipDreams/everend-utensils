"""Changing a text must not damage anything else on the page."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz

from src.processors.pdf_edit_script import PDFEditScript
from src.processors.pdf_editor_processor import PDFEditorProcessor


def _spans(page: fitz.Page) -> list[dict]:
    return [span for block in page.get_text("dict", flags=0)["blocks"] for line in block["lines"] for span in line["spans"]]


def _text(page: fitz.Page) -> str:
    return " ".join(page.get_text().replace("\u00a0", " ").split())


class TextEngineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source, self.output = self.root / "source.pdf", self.root / "edited.pdf"

    def _draw(self, draw) -> None:
        with fitz.open() as document:
            draw(document.new_page(width=420, height=600))
            document.save(self.source)

    def _replace(self, *pairs: tuple[str, str]) -> tuple[fitz.Page, dict]:
        self.output = self.root / f"edited-{len(list(self.root.iterdir()))}.pdf"
        report = PDFEditScript().apply(self.source, self.output, [{"action": "replace_text", "find": old, "replace": new} for old, new in pairs])
        document = fitz.open(self.output)
        self.addCleanup(document.close)
        return document[0], report

    def _export(self, old: str, new: str, extra_width: float = 20, **options) -> dict:
        """Edit the first span that contains a text, as the visual editor does."""
        processor = PDFEditorProcessor()
        inspection = processor.inspect(self.source)
        page = inspection["pages"][0]
        block = next(item for item in page["text_blocks"] if old in item["text"])
        run = {key: block[key] for key in ("text", "font", "font_xref", "size", "color", "flags", "origin")}
        text = block["text"].replace(old, new)
        item = {
            "id": "object-7", "page_id": page["id"], "type": "edit_text", "z_index": 1, "style": {},
            "bounds": {**block["bounds"], "width": block["bounds"]["width"] + extra_width},
            "payload": {"text": text, "original_text": block["text"], "runs": [{**run, "text": text}], "original_runs": [run], "original_bounds": [block["bounds"]]},
        }
        return processor.export(self.source, self.output, {"schema_version": 1, "source": {"fingerprint": inspection["fingerprint"]}, "objects": [item], "export_options": options})

    def _reportlab(self, font_file: str, text: str) -> None:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas

        path = Path("C:/Windows/Fonts") / font_file
        if not path.is_file():
            self.skipTest(f"{font_file} is needed for this fixture")
        pdfmetrics.registerFont(TTFont(f"Everend{path.stem}", str(path)))
        canvas = Canvas(str(self.source))
        canvas.setFont(f"Everend{path.stem}", 14)
        canvas.drawString(72, 720, text)
        canvas.save()

    def test_changing_a_word_keeps_the_lines_above_and_below(self):
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph, SimpleDocTemplate

        words = "El presente acuerdo se firma entre ambas partes y tiene validez por un plazo de doce meses, prorrogable por escrito con treinta dias de aviso previo a la otra parte. "
        for leading in (12, 10, 9):
            with self.subTest(leading=leading):
                SimpleDocTemplate(str(self.source)).build([Paragraph(words * 3, ParagraphStyle("tight", fontName="Helvetica", fontSize=10, leading=leading))])
                with fitz.open(self.source) as document:
                    before = _text(document[0]).split()
                page, report = self._replace(("doce", "seis"))
                self.assertEqual(sorted(_text(page).split()), sorted("seis" if word == "doce" else word for word in before))
                self.assertEqual(report["warning_details"], [])

    def test_embedded_subset_is_reused(self):
        self._reportlab("calibri.ttf", "Importe total del contrato")
        page, report = self._replace(("total", "neto"))
        self.assertIn("Importe neto del contrato", _text(page))
        self.assertEqual({span["font"] for span in _spans(page)}, {"Calibri"})
        self.assertEqual(report["warnings"], [])

    def test_embedded_cff_font_is_reused(self):
        self._draw(lambda page: (page.insert_font(fontname="cff", fontbuffer=fitz.Font("tiro").buffer), page.insert_text((40, 60), "Cuenta CFF", fontname="cff")))
        with fitz.open(self.source) as document:
            self.assertNotEqual(document.extract_font(document[0].get_fonts()[0][0])[1], "ttf")
            names = {span["font"] for span in _spans(document[0])}
        result = self._export("Cuenta", "Año fijo", allow_font_fallback=False)
        self.assertEqual(result["warnings"], [])
        with fitz.open(self.output) as document:
            self.assertEqual(_text(document[0]), "Año fijo CFF")
            self.assertEqual({span["font"] for span in _spans(document[0])}, names)

    def test_only_missing_letters_change_font_and_it_is_reported(self):
        self._reportlab("calibri.ttf", "Ciudad Lima")
        page, report = self._replace(("Lima", "Limaž"))
        self.assertEqual(_text(page), "Ciudad Limaž")
        # The letter comes from the installed font of the same family.
        self.assertEqual({span["font"].split()[0] for span in _spans(page)}, {"Calibri"})
        detail = report["warning_details"][0]
        self.assertEqual((detail["page"], detail["code"], detail["characters"]), (1, "letters_substituted", "ž"))
        self.assertTrue(detail["object_id"])
        self.assertEqual(report["warnings"], [f"Página 1: {detail['message']}"])

    def test_links_and_highlights_stay(self):
        def draw(page):
            page.insert_text((40, 60), "Visit our site today")
            page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(60, 50, 110, 63), "uri": "https://example.com"})
            page.add_highlight_annot(fitz.Rect(40, 50, 100, 63))
        self._draw(draw)
        page, _ = self._replace(("Visit", "See"))
        self.assertEqual([link["uri"] for link in page.get_links()], ["https://example.com"])
        self.assertEqual([annotation.type[1] for annotation in page.annots()], ["Highlight"])

    def test_written_text_has_no_joined_letters(self):
        path = Path("C:/Windows/Fonts/calibri.ttf")
        if not path.is_file():
            self.skipTest("calibri.ttf is needed for this fixture")
        self._draw(lambda page: page.insert_text((40, 60), "Texto fácil flota de tiffany", fontname="whole", fontfile=str(path)))
        page, report = self._replace(("fácil", "oficina afín"))
        self.assertIn("oficina afín flota de tiffany", _text(page))
        self.assertTrue(page.search_for("oficina afín"))
        self.assertFalse(set(page.get_text(flags=fitz.TEXT_PRESERVE_LIGATURES)) & set("ﬀﬁﬂﬃﬄ"))

    def test_joined_letters_of_the_document_can_be_found(self):
        self._draw(lambda page: (page.insert_font(fontname="cff", fontbuffer=fitz.Font("tiro").buffer), page.insert_text((40, 60), "Plazo de\ufb01nido", fontname="cff")))
        page, report = self._replace(("definido", "final"))
        self.assertEqual((report["edits"][0]["matches"], _text(page)), (1, "Plazo final"))

    def test_transparency_outline_scale_and_spacing_are_kept(self):
        def draw(page):
            page.insert_text((40, 60), "Half opaque text", fontsize=16, fill_opacity=0.3)
            page.insert_text((40, 100), "Outlined text", fontsize=20, render_mode=1, color=(1, 0, 0))
            page.insert_text((40, 140), "Wide scaled", fontsize=14, morph=(fitz.Point(40, 140), fitz.Matrix(1.6, 1)))
        self._draw(draw)
        page, _ = self._replace(("opaque", "clear"), ("Outlined", "Outline"), ("Wide", "Wine"))
        traces = {"".join(chr(item[0]) for item in span["chars"]): span for span in page.get_texttrace()}
        self.assertAlmostEqual(traces["Half clear text"]["opacity"], 0.3, places=2)
        self.assertEqual((traces["Outline text"]["type"], traces["Outline text"]["color"]), (1, (1.0, 0.0, 0.0)))
        width = fitz.get_text_length("Wine scaled", fontsize=14) * 1.6
        box = fitz.Rect(traces["Wine scaled"]["bbox"])
        self.assertAlmostEqual(box.width, width, delta=0.5)

    def test_tilted_and_vertical_text_is_blocked_with_a_reason(self):
        def draw(page):
            page.insert_text((40, 60), "Clave recta")
            page.insert_text((40, 300), "Clave vertical", rotate=90)
            page.insert_text((200, 300), "Clave inclinada", morph=(fitz.Point(200, 300), fitz.Matrix(20)))
        self._draw(draw)
        blocks = PDFEditorProcessor().inspect(self.source)["pages"][0]["text_blocks"]
        self.assertEqual({block["text"]: "locked_reason" in block for block in blocks}, {"Clave recta": False, "Clave vertical": True, "Clave inclinada": True})
        page, report = self._replace(("Clave", "Llave"))
        self.assertEqual(report["edits"][0]["matches"], 1)
        self.assertEqual([(item["code"], item["matches"]) for item in report["warning_details"]], [("text_locked", 2)])
        self.assertIn("Clave vertical", _text(page))
        self.output = self.root / "blocked.pdf"
        with self.assertRaisesRegex(ValueError, "inclinado o es vertical"):
            self._export("Clave vertical", "Otra")
        self.assertFalse(self.output.exists())
        self._export("Clave vertical", "")  # Deleting it needs no layout.
        with fitz.open(self.output) as document:
            self.assertNotIn("vertical", document[0].get_text())

    def test_long_text_uses_free_space_before_shrinking(self):
        self._draw(lambda page: page.insert_text((40, 60), "Corto", fontsize=12))
        details = self._export("Corto", "Un texto bastante más largo que el anterior", extra_width=0)["warning_details"]
        self.assertEqual([(item["object_id"], item["code"]) for item in details], [("object-7", "text_expanded")])
        with fitz.open(self.output) as document:
            self.assertAlmostEqual(_spans(document[0])[0]["size"], 12, places=1)

    def test_text_that_does_not_fit_in_a_cell_shrinks_inside_it(self):
        def draw(page):
            page.draw_rect(fitz.Rect(38, 46, 78, 64))
            page.insert_text((52, 60), "7.00", fontsize=10)
            page.insert_text((82, 60), "KEEP", fontsize=10)
        self._draw(draw)
        details = self._export("7.00", "1234567.00", extra_width=60)["warning_details"]
        self.assertEqual([item["code"] for item in details], ["text_shrunk"])
        self.assertLess(details[0]["size"], details[0]["original_size"])
        with fitz.open(self.output) as document:
            span = next(item for item in _spans(document[0]) if "1234567" in item["text"])
            self.assertGreaterEqual(span["bbox"][0], 38)
            self.assertLessEqual(span["bbox"][2], 78)
            self.assertIn("KEEP", document[0].get_text())

    def test_export_stops_if_something_else_would_change(self):
        self._draw(lambda page: (page.insert_text((40, 60), "Cambia esto"), page.insert_text((40, 72), "No toques esto")))
        with mock.patch("src.processors.pdf_text_edit.PageTextEditor._marks", return_value=[fitz.Rect(30, 40, 200, 80)]):
            with self.assertRaisesRegex(RuntimeError, "Se detuvo la exportación"):
                self._replace(("Cambia", "Nuevo"))
        self.assertFalse(self.output.exists())

    def test_every_copy_of_a_layered_title_changes(self):
        def draw(page):
            page.insert_text((41, 61), "Oferta", fontsize=30, color=(0.7, 0.7, 0.7))
            page.insert_text((40, 60), "Oferta", fontsize=30, color=(1, 0, 0))
        self._draw(draw)
        self._export("Oferta", "Rebaja")
        with fitz.open(self.output) as document:
            spans = _spans(document[0])
            self.assertEqual([span["text"] for span in spans], ["Rebaja", "Rebaja"])
            self.assertEqual(len({span["color"] for span in spans}), 2)

    def test_text_of_an_annotation_is_not_mistaken_for_page_text(self):
        def draw(page):
            page.insert_text((40, 60), "Texto de la página")
            page.add_freetext_annot(fitz.Rect(40, 100, 200, 120), "Texto de la nota")
        self._draw(draw)
        page, report = self._replace(("Texto", "Dato"))
        self.assertIn("Dato de la página", _text(page))
        self.assertEqual([item["code"] for item in report["warning_details"]], ["text_locked"])
        self.assertEqual(next(page.annots()).info["content"], "Texto de la nota")

    def test_page_offset_and_rotation_do_not_move_the_text(self):
        for rotation in (0, 90, 180):
            with self.subTest(rotation=rotation):
                def draw(page):
                    page.insert_text((100, 200), "Importe 100")
                    page.set_cropbox(fitz.Rect(30, 50, 400, 500))
                    page.set_rotation(rotation)
                self._draw(draw)
                with fitz.open(self.source) as document:
                    origin = _spans(document[0])[0]["origin"]
                page, _ = self._replace(("100", "250"))
                span = _spans(page)[0]
                self.assertEqual(span["text"], "Importe 250")
                self.assertAlmostEqual(span["origin"][0], origin[0], places=1)
                self.assertAlmostEqual(span["origin"][1], origin[1], places=1)

    def test_warnings_reach_the_app_bridge_and_the_command_line(self):
        from src.agent_cli import main as cli
        from src.bridge.cli import BridgeServer
        from src.core.models import CancellationToken

        self._draw(lambda page: page.insert_text((40, 60), "Nombre: Ana"))
        inspection = PDFEditorProcessor().inspect(self.source)
        block = inspection["pages"][0]["text_blocks"][0]
        run = {**block, "text": "Nombre: Жан"}
        manifest = {"schema_version": 1, "source": {"fingerprint": inspection["fingerprint"]}, "objects": [{
            "id": "name", "page_id": "source-0", "type": "edit_text", "bounds": {**block["bounds"], "width": 200}, "style": {},
            "payload": {"text": run["text"], "original_text": block["text"], "runs": [run], "original_runs": [block], "original_bounds": [block["bounds"]]},
        }]}
        server = BridgeServer.__new__(BridgeServer)
        events: list[dict] = []
        server.emit, server._tokens, server._threads = events.append, {}, {}
        server._run_editor_export("job", self.source, self.output, {"manifest": manifest}, CancellationToken())
        self.assertEqual({key: events[-1]["warning_details"][0][key] for key in ("page", "object_id", "code")}, {"page": 1, "object_id": "name", "code": "letters_substituted"})

        script = self.root / "edits.json"
        script.write_text(json.dumps([{"action": "replace_text", "find": "Ana", "replace": "Жан"}]), encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(cli(["run", "edit_pdf", str(self.source), "--params", str(script), "--output", str(self.root / "out"), "--json"]), 0)
        item = json.loads(stdout.getvalue())["metadata"]["items"][0]
        self.assertEqual(item["warning_details"][0]["code"], "letters_substituted")
        self.assertTrue(all(isinstance(message, str) for message in item["warnings"]))


if __name__ == "__main__":
    unittest.main()
