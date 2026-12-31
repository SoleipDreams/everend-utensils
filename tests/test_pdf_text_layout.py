"""Paragraphs are recognized as a person sees them, and an edit keeps their shape."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import fitz
from PIL import Image, ImageChops

from src.processors.pdf_edit_script import PDFEditScript
from src.processors.pdf_editor_processor import PDFEditorProcessor


WORDS = "El presente acuerdo se firma entre ambas partes y tiene validez por un plazo de doce meses, prorrogable por escrito con treinta dias de aviso. "


def _lines(page: fitz.Page) -> dict[str, fitz.Rect]:
    """Visible lines by their text, joining the fragments that share a baseline."""
    rows: dict[int, list[dict]] = {}
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block["lines"]:
            for span in line["spans"]:
                if span["text"].strip():
                    rows.setdefault(round(span["origin"][1]), []).append(span)
    result = {}
    for spans in rows.values():
        spans.sort(key=lambda span: span["bbox"][0])
        area = fitz.Rect(spans[0]["bbox"])
        for span in spans:
            area |= span["bbox"]
        result["".join(span["text"] for span in spans).strip()] = area
    return result


def _pixels(page: fitz.Page) -> Image.Image:
    pixmap = page.get_pixmap(dpi=144, alpha=False)
    return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source, self.output = self.root / "source.pdf", self.root / "edited.pdf"

    def _build(self, *paragraphs) -> None:
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph, SimpleDocTemplate

        story = [item if not isinstance(item, tuple) else Paragraph(item[0], ParagraphStyle("p", fontName="Helvetica", **{"fontSize": 10, "leading": 12, **item[1]}), bulletText=item[2] if len(item) > 2 else None)
                 for item in paragraphs]
        SimpleDocTemplate(str(self.source)).build(story)

    def _draw(self, draw) -> None:
        with fitz.open() as document:
            draw(document.new_page(width=420, height=600))
            document.save(self.source)

    def _paragraphs(self) -> list[list[dict]]:
        found: dict[int, list[dict]] = {}
        for block in PDFEditorProcessor().inspect(self.source)["pages"][0]["text_blocks"]:
            found.setdefault(block["paragraph_id"], []).append(block)
        return list(found.values())

    def _summary(self) -> list[tuple[str, str]]:
        return [(" ".join(block["text"].strip() for block in blocks), blocks[0]["alignment"]) for blocks in self._paragraphs()]

    def _open(self, path: Path) -> fitz.Page:
        document = fitz.open(stream=path.read_bytes(), filetype="pdf")  # The file can be written again.
        self.addCleanup(document.close)
        return document[0]

    def _replace(self, *pairs: tuple[str, str]) -> tuple[fitz.Page, fitz.Page, list[dict]]:
        report = PDFEditScript().apply(self.source, self.output, [{"action": "replace_text", "find": old, "replace": new} for old, new in pairs])
        self.assertTrue(all(edit["matches"] for edit in report["edits"]), report)
        return self._open(self.source), self._open(self.output), report["warning_details"]

    def _whole_edit(self, old: str, new: str, *, separator: str = " ", style: dict | None = None, **payload) -> dict:
        """Edit a whole paragraph in one object, as the visual editor does."""
        blocks = next(blocks for blocks in self._paragraphs() if any(old in block["text"] for block in blocks))
        runs, previous = [], None
        for block in blocks:
            new_line = previous is not None and block["origin"][1] - previous["origin"][1] > block["size"] * 0.7
            runs.append({key: block[key] for key in ("font", "font_xref", "size", "color", "flags", "origin")} | {"text": (separator if new_line else "") + block["text"].strip()})
            previous = block
        edited = [{**run, "text": run["text"].replace(old, new)} for run in runs]
        area = [block["bounds"] for block in blocks]
        x0, y0 = min(b["x"] for b in area), min(b["y"] for b in area)
        width, height = max(b["x"] + b["width"] for b in area) - x0, max(b["y"] + b["height"] for b in area) - y0
        return {
            "id": "text", "page_id": "source-0", "type": "edit_text", "z_index": 1, "style": {"align": blocks[0]["alignment"], **(style or {})},
            "bounds": {"x": x0, "y": y0, "width": width, "height": height + 14},
            "payload": {"text": "".join(run["text"] for run in edited), "original_text": "".join(run["text"] for run in runs),
                        "runs": edited, "original_runs": runs, "original_bounds": area, **payload},
        }

    def _export(self, item: dict) -> tuple[fitz.Page, fitz.Page, list[dict]]:
        result = PDFEditorProcessor().export(self.source, self.output, {"schema_version": 1, "objects": [item]})
        return self._open(self.source), self._open(self.output), result["warning_details"]

    def assertOnlyChanged(self, before: fitz.Page, after: fitz.Page, *areas: fitz.Rect):
        # Letters are drawn at quarters of a pixel, so a shift of thousandths of a point can already change some greys.
        difference = ImageChops.difference(_pixels(before), _pixels(after)).convert("L").point(lambda value: 255 if value > 90 else 0)
        for area in areas:
            box = (area + (-2, -1, 2, 1)) * fitz.Matrix(2, 2)
            difference.paste(0, tuple(round(value) for value in box))
        self.assertIsNone(difference.getbbox())

    # -- Recognition

    def test_alignment_is_deduced_from_the_lines(self):
        title = "Un titulo centrado bastante largo que ocupa mas de una linea porque no cabe entero en la primera"
        self._build(
            ("Informe anual", {"alignment": 1, "fontSize": 16, "leading": 22}), (title, {"alignment": 1, "leftIndent": 90, "rightIndent": 90}),
            ("Lima, 3 de enero", {"alignment": 2}), (WORDS * 3, {"alignment": 4, "firstLineIndent": 20, "spaceBefore": 10}),
            (WORDS * 3, {"spaceBefore": 10}), (title, {"alignment": 2, "leftIndent": 200, "spaceBefore": 10}),
        )
        self.assertEqual([alignment for _, alignment in self._summary()], ["center", "center", "right", "justify", "left", "right"])

    def test_unsure_lines_are_left_aligned(self):
        self._draw(lambda page: (page.insert_text((40, 60), "Una sola"), page.insert_text((40, 120), "Otra linea bastante mas larga"), page.insert_text((60, 180), "Suelta")))
        self.assertEqual({alignment for _, alignment in self._summary()}, {"left"})

    def test_superscripts_and_subscripts_belong_to_their_line(self):
        self._build(("La energia E = mc<super>2</super> y el agua H<sub>2</sub>O segun la nota<super>12</super> citada. " + WORDS, {}))
        blocks, = self._paragraphs()
        self.assertEqual([(block["text"], block["script"]) for block in blocks if "script" in block], [("2", "super"), ("2", "sub"), ("12", "super")])

    def test_small_superscript_stored_as_another_line_is_joined(self):
        def draw(page):
            width = fitz.get_text_length("Nota", fontsize=12)
            page.insert_text((40, 60), "Nota", fontsize=12)
            page.insert_text((40 + width, 53.5), "3", fontsize=7)
            page.insert_text((40 + width + 4, 60), " al pie", fontsize=12)
        self._draw(draw)
        blocks, = self._paragraphs()
        self.assertEqual([(block["text"].strip(), block.get("script")) for block in blocks], [("Nota", None), ("3", "super"), ("al pie", None)])

    def test_list_items_stay_apart(self):
        items = [("Primero " + WORDS, {"leftIndent": 18, "bulletIndent": 4}, "\u2022"), ("Segundo " + WORDS, {"leftIndent": 18, "bulletIndent": 4}, "1."), ("Tercero", {"leftIndent": 18, "bulletIndent": 4}, "2."),
                 ("a) Cuarto", {}), ("b) Quinto", {}), ("- Sexto", {}), ("Texto normal", {})]
        self._build(*items)
        starts = [text for text, _ in self._summary()]
        for word in ("Primero", "Segundo", "Tercero", "Cuarto", "Quinto", "Sexto", "Texto"):
            self.assertEqual(sum(word in text for text in starts), 1)
        self.assertFalse(any(sum(word in text for word in ("Primero", "Segundo", "Tercero", "Cuarto", "Quinto", "Sexto", "Texto")) > 1 for text in starts))

    def test_a_number_that_starts_a_line_by_chance_does_not_break_the_paragraph(self):
        self._draw(lambda page: [page.insert_text((40, 60 + 13 * index), line) for index, line in enumerate(("El contrato se firma el dia", "12. de enero no se trabaja y", "la oficina permanece cerrada"))])
        self.assertEqual(len(self._paragraphs()), 1)

    def test_a_heading_is_not_part_of_the_text_below(self):
        self._draw(lambda page: (page.insert_text((40, 60), "Objeto", fontname="hebo"), page.insert_text((40, 73), "El presente contrato regula el servicio"), page.insert_text((40, 86), "que se presta en la sede principal")))
        self.assertEqual([len(blocks) for blocks in self._paragraphs()], [1, 2])

    def test_cells_are_not_joined(self):
        rows = [("Producto", "Precio"), ("Mesa", "1,250.00"), ("Silla", "80.00"), ("Banco", "7.50")]

        def by_columns(page):
            for column, x in enumerate((60, 260)):
                for index, row in enumerate(rows):
                    text = row[column]
                    page.insert_text((x - (fitz.get_text_length(text, fontsize=10) if column else 0), 60 + 13 * index), text, fontsize=10)

        def shaded(page):
            for index in range(3):
                page.draw_rect(fitz.Rect(50, 50 + 14 * index, 300, 64 + 14 * index), color=None, fill=(0.8, 0.85, 0.9) if index % 2 else (0.7, 0.7, 0.7))
            for index, text in enumerate(("Uno", "Dos", "Tres")):
                page.insert_text((60, 60 + 14 * index), text, fontsize=10)

        self._draw(by_columns)
        found = dict(self._summary())
        self.assertEqual({text: found.get(text) for text in ("1,250.00", "80.00", "7.50", "Mesa")}, {"1,250.00": "right", "80.00": "right", "7.50": "right", "Mesa": "left"})
        self._draw(shaded)
        self.assertEqual([text for text, _ in self._summary()], ["Uno", "Dos", "Tres"])

    def test_words_over_a_colour_do_not_break_the_paragraph(self):
        self._draw(lambda page: (page.draw_rect(fitz.Rect(38, 50, 100, 63.5), color=None, fill=(1, 0.9, 0.3)), page.insert_text((40, 60), "Destacado en la primera linea"), page.insert_text((40, 73), "y texto que sigue en la segunda")))
        self.assertEqual(len(self._paragraphs()), 1)

    def test_rotation_is_reported_and_the_text_stays_locked(self):
        def draw(page):
            page.insert_text((40, 60), "Recta")
            page.insert_text((40, 300), "Vertical", rotate=90)
            page.insert_text((200, 300), "Inclinada", morph=(fitz.Point(200, 300), fitz.Matrix(20)))
        self._draw(draw)
        found = {block["text"]: (block.get("rotation"), "locked_reason" in block) for blocks in self._paragraphs() for block in blocks}
        self.assertEqual(found, {"Recta": (None, False), "Vertical": (-90, True), "Inclinada": (-20, True)})

    # -- Writing

    def test_centred_and_right_aligned_text_keeps_its_axis(self):
        self._build(("Informe anual de resultados", {"alignment": 1, "fontSize": 16, "leading": 30}), ("Lima, 3 de enero", {"alignment": 2}), (WORDS * 2, {"spaceBefore": 10}))
        for title, date in (("Informe anual y consolidado de todos los resultados", "Lima, 30 de septiembre de 2026"), ("Informe", "Hoy")):
            with self.subTest(title=title):
                before, after, warnings = self._replace(("Informe anual de resultados", title), ("Lima, 3 de enero", date))
                old, new = _lines(before), _lines(after)
                center = lambda area: (area.x0 + area.x1) / 2
                self.assertAlmostEqual(center(new[title]), center(old["Informe anual de resultados"]), delta=0.3)
                self.assertAlmostEqual(new[date].x1, old["Lima, 3 de enero"].x1, delta=0.3)
                self.assertEqual(warnings, [])
                self.assertOnlyChanged(before, after, old["Informe anual de resultados"], new[title], old["Lima, 3 de enero"], new[date])

    def test_cells_keep_their_alignment_and_their_borders(self):
        def draw(page):
            for x in (50, 150, 250, 350):
                page.draw_line((x, 50), (x, 70))
            for y in (50, 70):
                page.draw_line((50, y), (350, y))
            page.insert_text((56, 63), "Mesa", fontsize=10)
            page.insert_text((200 - fitz.get_text_length("10", fontsize=10) / 2, 63), "10", fontsize=10)
            page.insert_text((344 - fitz.get_text_length("80.00", fontsize=10), 63), "80.00", fontsize=10)
        self._draw(draw)
        _, after, _ = self._replace(("Mesa", "Mesa alta"), ("10", "1000"), ("80.00", "12,480.00"))
        words = {word[4]: word for word in after.get_text("words")}
        self.assertAlmostEqual(words["Mesa"][0], 56, delta=0.3)
        self.assertAlmostEqual((words["1000"][0] + words["1000"][2]) / 2, 200, delta=0.3)
        self.assertAlmostEqual(words["12,480.00"][2], 344, delta=0.3)
        _, after, warnings = self._replace(("80.00", "Precio pendiente de confirmar"))
        self.assertGreaterEqual(min(word[0] for word in after.get_text("words") if word[4] == "Precio"), 250)
        self.assertTrue(warnings)

    def test_other_lines_of_a_centred_paragraph_do_not_change(self):
        lines = ("ACTA DE ENTREGA", "Oficina principal de Lima", "Enero")
        self._draw(lambda page: [page.insert_text((210 - fitz.get_text_length(line, fontsize=12) / 2, 60 + 15 * index), line, fontsize=12) for index, line in enumerate(lines)])
        self.assertEqual([alignment for _, alignment in self._summary()], ["center"])
        before, after, _ = self._replace(("Oficina principal", "Oficina secundaria y almacen"))
        new = _lines(after)
        changed = new["Oficina secundaria y almacen de Lima"]
        self.assertAlmostEqual((changed.x0 + changed.x1) / 2, 210, delta=0.4)
        self.assertOnlyChanged(before, after, changed)
        # The same, when the whole paragraph is a single edit.
        before, after, _ = self._export(self._whole_edit("Oficina principal", "Oficina secundaria y almacen", separator="\n"))
        self.assertOnlyChanged(before, after, changed)

    def test_editing_a_word_keeps_indents_bullets_and_the_other_lines(self):
        shapes = {
            "justified with an indent": (WORDS * 3, {"alignment": 4, "firstLineIndent": 20}),
            "hanging number": ("Tercero " + WORDS * 2, {"leftIndent": 24, "bulletIndent": 4}, "3."),
            "plain": (WORDS * 3, {}),
        }
        for name, shape in shapes.items():
            with self.subTest(name):
                self._build(shape)
                before, after, warnings = self._export(self._whole_edit("ambas partes", "ambas panes"))
                changed = [area for text, area in _lines(before).items() if "ambas partes" in text]
                self.assertEqual(list(_lines(after)), [text.replace("ambas partes", "ambas panes") for text in _lines(before)])
                self.assertOnlyChanged(before, after, *changed)
                self.assertEqual(warnings, [])

    def test_superscripts_keep_their_rise_and_size(self):
        self._build(("La energia E = mc<super>2</super> y el agua H<sub>2</sub>O segun la nota. " + WORDS, {"fontSize": 11, "leading": 15}))
        before, after, _ = self._export(self._whole_edit("La energia", "Toda la energia"))

        def scripts(page: fitz.Page) -> list[tuple[float, float]]:
            spans = [span for block in page.get_text("dict", flags=0)["blocks"] for line in block["lines"] for span in line["spans"]]
            base = next(span["origin"][1] for span in spans if "energia" in span["text"])
            return [(round(span["size"], 1), round(span["origin"][1] - base, 1)) for span in spans if span["text"].strip() == "2"]

        self.assertEqual(len(scripts(before)), 2)
        self.assertEqual(scripts(after), scripts(before))

    def test_unchanged_text_is_not_written_again_but_a_new_alignment_is(self):
        self._build(("Informe anual", {"alignment": 1, "fontSize": 16, "leading": 22}), (WORDS * 3, {}))
        before, after, _ = self._export(self._whole_edit("Informe", "Informe", original_align="center"))
        self.assertOnlyChanged(before, after)
        item = self._whole_edit("El presente", "El presente", style={"align": "right"}, original_align="left")
        before, after, _ = self._export(item)
        rights = [area.x1 for text, area in _lines(after).items() if text != "Informe anual"]
        self.assertLess(max(rights) - min(rights), 1)
        self.assertGreater(abs(min(area.x0 for area in _lines(after).values()) - max(area.x0 for text, area in _lines(after).items() if text != "Informe anual")), 5)


if __name__ == "__main__":
    unittest.main()
