"""Rellenar en serie: cada fila de la tabla da un documento, y sus datos no llegan al historial."""

import asyncio
import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import fitz
from PIL import Image

from src.agent_cli import main as cli
from src.core.job_queue import JobStore
from src.core.models import CancellationToken, OperationRequest
from src.core.operation_service import OperationService
from src.core.plans import plan_operation
from src.mcp.server import create_server
from src.utils.file_manager import OutputManager
from src.utils.safe_names import fill_pattern, safe_name, unique_name


def certificate(path: Path) -> Path:
    with fitz.open() as document:
        page = document.new_page(width=842, height=595)
        page.draw_rect((30, 30, 812, 565), width=2)
        page.draw_line((200, 252), (642, 252))
        for y, text, size in ((120, "CONSTANCIA", 36), (180, "Se otorga la presente a", 16), (240, "{{Nombre}}", 30)):
            page.insert_text((421 - fitz.get_text_length(text, "tibo", size) / 2, y), text, fontname="tibo", fontsize=size)
        for y, text in ((400, "DNI: {{dni}}"), (414, "Cargo: {{cargo}}"), (428, "Curso: «curso»")):
            page.insert_text((60, y), text, fontsize=11)
        document.save(str(path))
    return path


def form(path: Path) -> Path:
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 80), "Ficha")
        for name, area, kind, extra in (
            ("Nombre", (72, 100, 272, 120), fitz.PDF_WIDGET_TYPE_TEXT, {}), ("Nombre", (72, 140, 272, 160), fitz.PDF_WIDGET_TYPE_TEXT, {}),
            ("acepta", (72, 180, 90, 198), fitz.PDF_WIDGET_TYPE_CHECKBOX, {}), ("pais", (72, 210, 272, 230), fitz.PDF_WIDGET_TYPE_COMBOBOX, {"choice_values": ["Perú", "Chile"]}),
        ):
            widget = fitz.Widget()
            widget.rect, widget.field_name, widget.field_type = fitz.Rect(area), name, kind
            for key, value in extra.items():
                setattr(widget, key, value)
            page.add_widget(widget)
        document.save(str(path))
    return path


def table(path: Path, *rows) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as target:
        csv.writer(target, delimiter=";").writerows(rows)
    return path


def lines(page) -> dict[str, tuple[float, float, float, float]]:
    return {"".join(span["text"] for span in line["spans"]).replace("\xa0", " ").strip(): line["bbox"] for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])}


class SeriesCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.template = certificate(self.root / "constancia.pdf")
        self.table = table(self.root / "datos.csv", ["Lista de participantes"], ["NOMBRE ", "Dni", "Cargo", "Curso", "Nota"], ["Ana Prueba", "00123", "Analista", "Excel", ""],
                           ["Bruno Ficticio", "00456", "", "Word", ""], ["Ana Prueba", "7", "Jefa", "PDF", ""])

    def run_series(self, **params):
        return OperationService(OutputManager(self.root / "out")).run(OperationRequest("fill_series", [self.template], {"table": str(self.table), **params}, self.root / "out"))

    def plan(self, **params):
        return plan_operation("fill_series", [self.template], {"table": str(self.table), **params})


class SeriesTests(SeriesCase):
    def test_one_document_per_row(self):
        before = self.template.read_bytes()
        result = self.run_series()
        self.assertEqual([path.name for path in result.output_files], ["constancia Ana Prueba.pdf", "constancia Bruno Ficticio.pdf", "constancia Ana Prueba (2).pdf"])
        with fitz.open(result.output_files[1]) as document:
            found = lines(document[0])
            self.assertIn("DNI: 00456", found)
            self.assertIn("Cargo:", found)
            self.assertIn("Curso: Word", found)
            x0, _, x1, _ = found["Bruno Ficticio"]
            self.assertAlmostEqual((x0 + x1) / 2, 421, delta=1)
            self.assertNotIn("{{", document[0].get_text())
        self.assertTrue(any("Fila 4: hay celdas vacías" in warning for warning in result.metadata["warnings"]))
        self.assertEqual(self.template.read_bytes(), before)
        self.assertEqual(self.run_series().output_files[0].parent.name, "constancia_serie_2")

    def test_long_names_shrink_inside_the_frame_and_values_are_not_marks(self):
        table(self.table, ["nombre", "dni", "cargo", "curso"], ["María Fernanda de los Ángeles Ejemplo Inventado-Apellidolargo y Compuesto", "{{cargo}}", "«curso»", "X" * 30])
        result = self.run_series()
        with fitz.open(result.output_files[0]) as document:
            found = lines(document[0])
            box = next(box for text, box in found.items() if text.startswith("María"))
            self.assertGreater(box[0], 35)
            self.assertLess(box[2], 807)
            self.assertAlmostEqual((box[0] + box[2]) / 2, 421, delta=1)
            self.assertIn("DNI: {{cargo}}", found)
            self.assertIn("Cargo: «curso»", found)
            pixmap = document[0].get_pixmap()
            picture = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples).convert("L")
            self.assertLess(min(picture.crop((100, 210, 700, 250)).tobytes()), 60)
            self.assertGreater(min(picture.crop((32, 210, 35, 250)).tobytes()), 200)
        self.assertTrue(any("más pequeña" in warning for warning in result.metadata["warnings"]))

    def test_independent_lines_stay_apart_when_one_does_not_fit(self):
        table(self.table, ["nombre", "dni", "cargo", "curso"], ["Ana", "1", "palabra " * 22, "Excel"])
        with fitz.open(self.run_series().output_files[0]) as document:
            found = lines(document[0])
        self.assertIn("DNI: 1", found)
        self.assertIn("Curso: Excel", found)

    def test_a_name_alone_on_the_page_stays_centred(self):
        with fitz.open() as document:
            document.new_page(width=600, height=400).insert_text((300 - fitz.get_text_length("{{nombre}}", fontsize=24) / 2, 200), "{{nombre}}", fontsize=24)
            document.save(str(self.template))
        with fitz.open(self.run_series().output_files[1]) as document:
            x0, _, x1, _ = lines(document[0])["Bruno Ficticio"]
        self.assertAlmostEqual((x0 + x1) / 2, 300, delta=1)

    def test_form_fields(self):
        form(self.template)
        table(self.table, ["Nombre", "Acepta", "País"], ["Ana Prueba", "sí", "peru"], ["Bruno Ficticio", "no", "Atlántida"])
        result = self.run_series()
        with fitz.open(result.output_files[0]) as document:
            widgets = [(widget.field_name, widget.rect.y0, widget.field_value) for widget in document[0].widgets()]
        self.assertEqual(widgets, [("Nombre", 100, "Ana Prueba"), ("Nombre", 140, "Ana Prueba"), ("acepta", 180, "Yes"), ("pais", 210, "Perú")])
        self.assertTrue(any("opciones" in warning for warning in result.metadata["warnings"]))
        joined = self.run_series(join=True)
        self.assertEqual([path.name for path in joined.output_files], ["constancia en serie.pdf"])
        with fitz.open(joined.output_files[0]) as document:
            self.assertIn("Ana Prueba", document[0].get_text())
            self.assertIn("Bruno Ficticio", document[1].get_text())
            self.assertFalse(list(document[0].widgets()))

    def test_proposal(self):
        plan = self.plan(preview_row=4)
        self.assertTrue(plan["ready"])
        self.assertEqual((plan["header_row"], plan["documents"], plan["unused_columns"]), (2, 3, ["Nota"]))
        self.assertEqual({mark["name"]: (mark["column"], mark["status"]) for mark in plan["marks"]},
                         {"Nombre": ("NOMBRE", "matched"), "dni": ("Dni", "matched"), "cargo": ("Cargo", "matched"), "curso": ("Curso", "matched")})
        self.assertEqual(plan["empty_cells"], [{"row": 4, "column": "Cargo", "reason": "empty"}])
        self.assertEqual((plan["preview"]["row"], len(plan["preview"]["pictures"])), (4, 1))
        self.assertFalse((self.root / "out").exists())

    def test_what_is_missing_has_to_be_decided(self):
        table(self.table, ["Persona", "DNI"], ["Ana Prueba", "1"])
        plan = self.plan()
        self.assertFalse(plan["ready"])
        self.assertEqual(plan["missing"], ["Nombre", "cargo"])
        self.assertEqual({mark["name"]: mark["status"] for mark in plan["marks"]}["curso"], "unchanged")
        with self.assertRaisesRegex(ValueError, "Nombre, cargo"):
            self.run_series()
        result = self.run_series(matching={"NOMBRE": "persona", "cargo": ""}, name_pattern="Constancia {persona}: {fila}")
        self.assertEqual(result.output_files[0].name, "Constancia Ana Prueba- 2.pdf")
        with fitz.open(result.output_files[0]) as document:
            self.assertIn("Curso: «curso»", lines(document[0]))
        for params, message in (({"matching": {"nada": "DNI"}}, "nada"), ({"matching": {"Nombre": "Edad"}}, "Edad"), ({"rows": "9-3"}, "filas"), ({"rows": "50"}, "No hay datos"),
                                ({"name_pattern": "{edad}"}, "edad"), ({"table": ""}, "Elige la tabla")):
            with self.subTest(message=message), self.assertRaisesRegex((ValueError, FileNotFoundError), message):
                self.run_series(**params)

    def test_chosen_rows_and_a_row_that_fails(self):
        table(self.table, ["nombre", "dni", "cargo", "curso"], ["Ana", "1", "a", "b"], ["SECRETO" * 60, "2", "a", "b"], ["Carla", "3", "a", "b"], ["Dario", "4", "a", "b"])
        result = self.run_series(rows="2-4")
        self.assertEqual(len(result.output_files), 2)
        self.assertEqual([item["status"] for item in result.metadata["items"]], ["completed", "failed", "completed"])
        self.assertNotIn("SECRETO", json.dumps(result.metadata))

    def test_cancelling_leaves_nothing_behind(self):
        token = CancellationToken()
        service = OperationService(OutputManager(self.root / "out"))
        with self.assertRaises(RuntimeError):
            service.run(OperationRequest("fill_series", [self.template], {"table": str(self.table)}, self.root / "out"), cancellation_token=token, status_callback=lambda _message: token.cancel())
        self.assertEqual([path for path in (self.root / "out").rglob("*") if path.is_file()], [])


class AgentTests(SeriesCase):
    def test_the_history_never_holds_the_rows(self):
        store = JobStore(self.root / "jobs.sqlite3")
        store.add_approved_folder(self.root)
        original = store.enqueue
        store.enqueue = lambda *args: original(*args[:5], self.root / "out", True)
        server, manager = create_server(store)
        self.addCleanup(manager.shutdown)
        handler = server.get_request_handler("tools/call").handler

        def call(**arguments):
            return asyncio.run(handler(None, SimpleNamespace(name="run_fill_series", arguments={"input_files": [str(self.template)], "table": str(self.table), **arguments}))).structured_content

        preview = call(preview_only=True)
        self.assertEqual((preview["output_files"], preview["plan"]["documents"], preview["plan"]["ready"]), ([], 3, True))
        self.assertNotIn("Ana Prueba", json.dumps(store.list_jobs()))
        done = call(matching={"cargo": ""}, name_pattern="Documento {fila}", rows="3")
        self.assertEqual([Path(path).name for path in done["output_files"]], ["Documento 3.pdf"])
        history = json.dumps(store.list_jobs(), ensure_ascii=False)
        for value in ("Ana Prueba", "00123", "Analista"):
            self.assertNotIn(value, history)
        with tempfile.TemporaryDirectory() as other:
            outside = table(Path(other) / "ajena.csv", ["nombre"], ["x"])
            self.assertIn("aprobada", call(table=str(outside))["error"])

    def test_command_line(self):
        def run(*arguments):
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                code = cli(["run", "fill_series", str(self.template), "--set", f"table={self.table}", "--output", str(self.root / "out"), "--json", *arguments])
            return code, json.loads(output.getvalue())

        code, payload = run("--set", "preview_only=true")
        self.assertEqual((code, payload["output_files"], payload["metadata"]["plan"]["documents"]), (0, [], 3))
        code, payload = run("--set", 'matching={"cargo": "Nota"}', "--set", "join=true")
        self.assertEqual((code, len(payload["output_files"])), (0, 1))


class NameTests(unittest.TestCase):
    def test_safe_names(self):
        for text, expected in (("a/b:c*?", "a-b-c--"), ("CON", "_CON"), ("nul.txt", "_nul.txt"), (" . fin. ", "fin"), ("uno\r\ndos\u202efdp", "uno dosfdp"), ("...", ""), ("Ñandú", "Ñandú")):
            with self.subTest(text=text):
                self.assertEqual(safe_name(text), expected)
        self.assertLessEqual(len(safe_name("á" * 500)), 120)
        taken: set[str] = set()
        self.assertEqual([unique_name(name, taken) for name in ("Acta", "ACTA", "acta (2)")], ["Acta", "ACTA (2)", "acta (2) (2)"])

    def test_empty_pieces_leave_no_loose_separators(self):
        values = {"fecha": "", "tipo": "Factura", "numero": "F001-1", "emisor": ""}
        for pattern, expected in (("{fecha} {tipo} {numero} {emisor}", "Factura F001-1"), ("{tipo} - {fecha} - {numero}", "Factura - F001-1"), ("{fecha}_{tipo}_{emisor}", "Factura"), ("{tipo} ({emisor}) {numero}", "Factura F001-1")):
            with self.subTest(pattern=pattern):
                self.assertEqual(safe_name(fill_pattern(pattern, values)), expected)


if __name__ == "__main__":
    unittest.main()
