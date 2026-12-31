"""OCR, contraseñas, tablas a Excel y comparación de documentos."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import fitz

from src.processors.ocr_engine import OcrUnavailable, OcrWord, choose_language, parse_tesseract
from src.processors.pdf_edit_script import PDFEditScript
from src.processors.pdf_tools import PDFTools
from src.processors.xlsx_writer import cell_number, write_workbook


def text_pdf(path: Path, *pages: list[str]) -> Path:
    with fitz.open() as document:
        for lines in pages:
            page = document.new_page()
            for index, line in enumerate(lines):
                page.insert_text((72, 90 + index * 20), line, fontsize=12)
        document.save(path)
    return path


def scan(source: Path, target: Path, rotation: int = 0) -> Path:
    """Convierte cada página en una imagen, como un escáner."""
    with fitz.open(source) as document, fitz.open() as result:
        for page in document:
            image = page.get_pixmap(dpi=200)
            if rotation:
                # La imagen se guarda tumbada y la página se gira para verse derecha.
                turned = result.new_page(width=page.rect.height, height=page.rect.width)
                turned.insert_image(turned.rect, pixmap=image, rotate=rotation)
                turned.set_rotation(rotation)
            else:
                result.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, pixmap=image)
        result.save(target)
    return target


class FakeSession:
    max_dimension = 10000

    def __init__(self, language):
        self.language = language

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def recognize(self, image):
        zoom = 300 / 72
        return [OcrWord("Compañía", 72 * zoom, 80 * zoom, 60 * zoom, 12 * zoom), OcrWord("東京", 140 * zoom, 80 * zoom, 24 * zoom, 12 * zoom)]


class ToolCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "salida.pdf"


class OcrTests(ToolCase):
    def test_layer_is_invisible_searchable_and_in_place(self):
        source = scan(text_pdf(self.root / "a.pdf", ["Texto que se escanea"]), self.root / "scan.pdf")
        report = PDFTools.ocr_pdf(source, self.output, session_factory=FakeSession)
        self.assertEqual(report, {"pages": 1, "words": 2})
        with fitz.open(source) as before, fitz.open(self.output) as after:
            self.assertEqual(before[0].get_pixmap().samples, after[0].get_pixmap().samples)
            box = after[0].search_for("Compañía")[0]
            self.assertAlmostEqual(box.x0, 72, delta=1.5)
            self.assertAlmostEqual(box.x1, 132, delta=3)
            self.assertIn("東京", after[0].get_text())

    def test_pages_with_text_are_left_alone(self):
        source = text_pdf(self.root / "a.pdf", ["Una pagina con texto real y seleccionable"])
        self.assertEqual(PDFTools.ocr_pdf(source, self.output, session_factory=FakeSession)["pages"], 0)
        self.assertFalse(self.output.exists())

    def test_redoing_every_page_replaces_the_old_layer_without_duplicates(self):
        source = scan(text_pdf(self.root / "a.pdf", ["Texto"]), self.root / "scan.pdf")
        with fitz.open(source) as document:
            document[0].insert_text((72, 90), "mal reconocido", render_mode=3)
            document[0].insert_text((300, 500), "Texto visible real")
            document[0].insert_text((138, 92), "Tokio")
            document.saveIncr()
        PDFTools.ocr_pdf(source, self.output, all_pages=True, session_factory=FakeSession)
        with fitz.open(source) as before, fitz.open(self.output) as after:
            text = after[0].get_text()
            self.assertEqual(before[0].get_pixmap().samples, after[0].get_pixmap().samples)
        self.assertIn("Texto visible real", text)
        self.assertIn("Tokio", text)
        self.assertNotIn("東京", text)

    def test_old_invisible_layer_is_removed(self):
        source = scan(text_pdf(self.root / "a.pdf", ["Texto"]), self.root / "scan.pdf")
        with fitz.open(source) as document:
            document[0].insert_text((72, 90), "mal reconocido", render_mode=3)
            document.saveIncr()
        PDFTools.ocr_pdf(source, self.output, all_pages=True, session_factory=FakeSession)
        with fitz.open(self.output) as after:
            self.assertNotIn("mal", after[0].get_text())
            self.assertIn("Compañía", after[0].get_text())

    def test_edited_ocr_text_replaces_the_scanned_pixels(self):
        source = scan(text_pdf(self.root / "a.pdf", ["Importe 1000", "Otra linea"]), self.root / "scan.pdf")
        searchable = self.root / "ocr.pdf"
        with fitz.open(source) as document:
            document[0].insert_text((72, 90), "Importe 1000", fontsize=12, render_mode=3)
            document[0].insert_text((72, 110), "Otra linea", fontsize=12, render_mode=3)
            document.save(searchable)
        PDFEditScript().apply(searchable, self.output, [{"action": "replace_text", "find": "1000", "replace": "7"}])
        with fitz.open(searchable) as before, fitz.open(self.output) as after:
            self.assertIn("Importe 7", after[0].get_text())
            old = fitz.Rect(128, 80, 147, 93)  # donde estaban las últimas cifras
            self.assertLess(min(before[0].get_pixmap(clip=old).samples), 90)
            self.assertGreater(min(after[0].get_pixmap(clip=old).samples), 240)
            other = fitz.Rect(72, 99, 200, 114)
            self.assertEqual(before[0].get_pixmap(clip=other).samples, after[0].get_pixmap(clip=other).samples)

    def test_language_matching(self):
        self.assertEqual(choose_language("auto", ["es-MX", "en-US"]), "es-MX")
        self.assertEqual(choose_language("en", ["es-MX", "en-US"]), "en-US")
        with self.assertRaisesRegex(OcrUnavailable, "es-MX"):
            choose_language("ru", ["es-MX"])
        with self.assertRaises(OcrUnavailable):
            choose_language("auto", [])

    def test_tesseract_table(self):
        table = "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t1\t10\t20\t30\t8\t95.1\tHola\n5\t1\t1\t1\t1\t2\t50\t20\t30\t8\t4\t~~\n4\t1\t1\t1\t1\t0\t1\t1\t1\t1\t-1\t\n"
        self.assertEqual(parse_tesseract(table), [OcrWord("Hola", 10, 20, 30, 8, 1)])

    @unittest.skipUnless(sys.platform == "win32", "Usa el OCR de Windows")
    def test_windows_engine_reads_straight_and_rotated_pages(self):
        plain = text_pdf(self.root / "a.pdf", ["Factura 2045 de la empresa", "Total pendiente 1250"])
        for rotation in (0, 90, 270):
            with self.subTest(rotation=rotation):
                source = scan(plain, self.root / f"scan{rotation}.pdf", rotation)
                output = self.root / f"out{rotation}.pdf"
                try:
                    PDFTools.ocr_pdf(source, output)
                except OcrUnavailable as exc:
                    self.skipTest(str(exc))
                with fitz.open(output) as result:
                    page = result[0]
                    self.assertIn("Factura 2045 de la empresa", page.get_text())
                    sizes = [span["size"] for block in page.get_text("dict")["blocks"] for line in block.get("lines", []) for span in line["spans"]]
                    self.assertTrue(all(abs(size - 12) < 1.2 for size in sizes), sizes)
                    found = page.search_for("Factura")[0] * page.rotation_matrix
                    self.assertAlmostEqual(found.x0, 72, delta=4)
                    self.assertAlmostEqual(found.y1, 92, delta=5)


class ProtectionTests(ToolCase):
    def test_round_trip(self):
        source = text_pdf(self.root / "a.pdf", ["Confidencial"])
        PDFTools.protect_pdf(source, self.output, "clave ñ", allow_print=False)
        with fitz.open(self.output) as locked:
            self.assertTrue(locked.needs_pass)
            self.assertFalse(locked.authenticate("otra"))
            self.assertTrue(locked.authenticate("clave ñ"))
            self.assertFalse(locked.permissions & fitz.PDF_PERM_PRINT)
            self.assertFalse(locked.permissions & fitz.PDF_PERM_COPY)
        free = self.root / "libre.pdf"
        with self.assertRaisesRegex(PermissionError, "no es correcta"):
            PDFTools.unlock_pdf(self.output, free, "otra")
        self.assertFalse(free.exists())
        PDFTools.unlock_pdf(self.output, free, "clave ñ")
        with fitz.open(free) as document:
            self.assertFalse(document.needs_pass)
            self.assertIn("Confidencial", document[0].get_text())
        with self.assertRaisesRegex(ValueError, "no tiene contraseña"):
            PDFTools.unlock_pdf(source, self.root / "x.pdf", "a")


class SpreadsheetTests(ToolCase):
    def test_numbers_are_only_converted_when_unambiguous(self):
        expected = {"12": "12", "-3,5": "-3.5", "1.234,56": "1234.56", "1,234.56": "1234.56", "0.25": "0.25",
                    "007": None, "1.234": None, "1,234": None, "31/12/2026": None, "=SUMA(A1)": None, "12345678901234567890": None}
        for text, value in expected.items():
            with self.subTest(text=text):
                self.assertEqual(cell_number(text), value)

    def test_tables_become_sheets(self):
        source = self.root / "tabla.pdf"
        with fitz.open() as document:
            page = document.new_page()
            for row, cells in enumerate((("Producto", "Precio"), ("Lápiz & goma", "1.234,50"), ("Código", "007"))):
                for column, cell in enumerate(cells):
                    box = fitz.Rect(72 + column * 150, 80 + row * 24, 222 + column * 150, 104 + row * 24)
                    page.draw_rect(box)
                    page.insert_text((box.x0 + 5, box.y1 - 8), cell, fontsize=10)
            document.save(source)
        output = self.root / "tabla.xlsx"
        self.assertEqual(PDFTools.tables_to_excel(source, output), {"tables": 1, "rows": 3})
        with zipfile.ZipFile(output) as book:
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
            self.assertIn("Lápiz &amp; goma", sheet)
            self.assertIn("<v>1234.50</v>", sheet)
            self.assertIn(">007</t>", sheet)
            self.assertIn("Página 1 - Tabla 1", book.read("xl/workbook.xml").decode())

    def test_scanned_table_is_read_after_ocr(self):
        plain = self.root / "tabla.pdf"
        with fitz.open() as document:
            page = document.new_page()
            for row, cells in enumerate((("Producto", "Precio"), ("Cuaderno", "125"), ("Regla", "80"))):
                for column, cell in enumerate(cells):
                    box = fitz.Rect(72 + column * 150, 80 + row * 24, 222 + column * 150, 104 + row * 24)
                    page.draw_rect(box)
                    page.insert_text((box.x0 + 5, box.y1 - 8), cell, fontsize=10)
            document.save(plain)
        source = scan(plain, self.root / "scan.pdf")
        with fitz.open(plain) as original, fitz.open(source) as document:
            for word in original[0].get_text("words"):
                document[0].insert_text((word[0], word[3] - 3), word[4], fontsize=10, render_mode=3)
            document.saveIncr()
        output = self.root / "tabla.xlsx"
        self.assertEqual(PDFTools.tables_to_excel(source, output), {"tables": 1, "rows": 3})
        with zipfile.ZipFile(output) as book:
            self.assertIn("<v>125</v>", book.read("xl/worksheets/sheet1.xml").decode())

    def test_repeated_sheet_names(self):
        output = write_workbook(self.root / "a.xlsx", [("A/B", [["x"]]), ("a b", [["y"]])])
        with zipfile.ZipFile(output) as book:
            self.assertIn('name="a b 2"', book.read("xl/workbook.xml").decode())

    def test_document_without_tables(self):
        source = text_pdf(self.root / "a.pdf", ["Solo un parrafo de texto normal"])
        report = PDFTools.tables_to_excel(source, self.root / "a.xlsx")
        self.assertEqual(report["tables"], 0)
        self.assertFalse((self.root / "a.xlsx").exists())


class ComparisonTests(ToolCase):
    base = [["Contrato de alquiler.", "El precio es 500 euros al mes.", "Firma del inquilino."], ["Anexo primero.", "Lista de muebles."], ["Clausula final.", "Fin del documento."]]

    def compare(self, before, after):
        return PDFTools.compare_pdfs(text_pdf(self.root / "a.pdf", *before), text_pdf(self.root / "b.pdf", *after), self.output)

    def test_identical(self):
        self.assertTrue(self.compare(self.base, self.base)["identical"])
        with fitz.open(self.output) as report:
            self.assertEqual(len(report), 4)
            self.assertIn("No se encontraron diferencias", report[0].get_text())

    def test_changed_word_is_located(self):
        changed = [[line.replace("500", "650") for line in page] for page in self.base]
        report = self.compare(self.base, changed)
        self.assertEqual((report["changes"], report["modified"]), (1, 1))
        self.assertEqual((report["differences"][0]["before"], report["differences"][0]["after"]), ("500", "650"))

    def test_inserted_page_does_not_shift_the_rest(self):
        report = self.compare(self.base, [self.base[0], ["Pagina nueva intercalada."], *self.base[1:]])
        self.assertEqual((report["added_pages"], report["removed_pages"], report["modified"], report["removed"]), ([2], [], 0, 0))
        report = self.compare(self.base, [self.base[0], self.base[2]])
        self.assertEqual((report["added_pages"], report["removed_pages"]), ([], [2]))

    def test_marks_cover_the_text_of_rotated_pages(self):
        paths = []
        for name, word in (("a", "viejo"), ("b", "NUEVO")):
            path = text_pdf(self.root / f"{name}.pdf", ["Texto comun", word])
            with fitz.open(path) as document:
                document[0].set_rotation(90)
                document.saveIncr()
            paths.append(path)
        PDFTools.compare_pdfs(*paths, self.output)
        with fitz.open(self.output) as report:
            page = report[1]
            text = page.search_for("NUEVO")[0]
            mark = next(item["rect"] for item in page.get_drawings() if item["fill"] and item["rect"].x0 > 400)
            self.assertGreater((text & mark).get_area(), text.get_area() * 0.8)

    def test_drawing_change_is_visual(self):
        before, after = text_pdf(self.root / "a.pdf", *self.base), self.root / "c.pdf"
        with fitz.open(before) as document:
            document[1].draw_rect((300, 300, 400, 380), fill=(0, 0, 1))
            document.save(after)
        report = PDFTools.compare_pdfs(before, after, self.output)
        self.assertEqual((report["visual_pages"], report["differences"][0]["page_after"]), (1, 2))


if __name__ == "__main__":
    unittest.main()
