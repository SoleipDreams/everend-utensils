"""Herramientas para IA: edición declarativa, servidor MCP y línea de comandos."""

import asyncio
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import fitz
from PIL import Image

from src.agent_cli import main as cli
from src.core.job_queue import JobStore, _process_exists
from src.mcp.server import all_mcp_tools, create_server
from src.processors.pdf_edit_script import ACTIONS, PDFEditScript, inspect_for_agent


def sample(path: Path) -> Path:
    document = fitz.open()
    first = document.new_page()
    first.insert_text((72, 72), "Contrato con ACME por 1000 euros")
    first.insert_text((72, 86), "Linea vecina que debe quedarse")
    first.insert_text((72, 200), "Clave secreta: ZX-81")
    widget = fitz.Widget()
    widget.rect, widget.field_name, widget.field_type = fitz.Rect(72, 300, 272, 320), "nombre", fitz.PDF_WIDGET_TYPE_TEXT
    first.add_widget(widget)
    box = fitz.Widget()
    box.rect, box.field_name, box.field_type = fitz.Rect(72, 340, 90, 358), "acepto", fitz.PDF_WIDGET_TYPE_CHECKBOX
    first.add_widget(box)
    document.new_page().insert_text((72, 72), "Segunda pagina de ACME")
    document.new_page().insert_text((72, 72), "Tercera pagina")
    document.save(str(path))
    document.close()
    return path


class TemporaryCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.pdf = sample(self.root / "contrato.pdf")


class EditScriptTests(TemporaryCase):
    def edit(self, *edits):
        target = self.root / "resultado.pdf"
        report = PDFEditScript().apply(self.pdf, target, list(edits))
        document = fitz.open(str(target))
        self.addCleanup(document.close)
        return document, report

    def test_replace_keeps_the_rest_of_the_document(self):
        document, report = self.edit({"action": "replace_text", "find": "ACME", "replace": "Compañía Everend"})
        self.assertEqual(report["edits"][0]["matches"], 2)
        text = " ".join(document[0].get_text().split())
        self.assertIn("Contrato con Compañía Everend por 1000 euros", text)
        self.assertIn("Linea vecina que debe quedarse", text)
        self.assertNotIn("ACME", "".join(page.get_text() for page in document))

    def test_replaced_text_keeps_its_baseline(self):
        target, _ = self.edit({"action": "replace_text", "find": "ACME", "replace": "Everend"})
        with fitz.open(target) as document:
            baselines = {span["text"].replace("\xa0", " ").strip(): span["origin"][1]
                         for block in document[0].get_text("dict")["blocks"] for line in block.get("lines", []) for span in line["spans"]}
        self.assertAlmostEqual(baselines["Contrato con Everend por 1000 euros"], 72, delta=0.5)
        self.assertAlmostEqual(baselines["Linea vecina que debe quedarse"], 86, delta=0.5)

    def test_asian_scripts_are_drawn_with_a_font_that_has_them(self):
        document, _ = self.edit(
            {"action": "replace_text", "find": "ACME", "replace": "世界"},
            {"action": "add_text", "page": 1, "text": "承認済 완료", "x": 72, "y": 400, "width": 300, "height": 40},
        )
        spans = [span for block in document[0].get_text("dict")["blocks"] for line in block.get("lines", []) for span in line["spans"]]
        drawn = {span["font"] for span in spans if any(ord(character) > 0x2E00 for character in span["text"])}
        self.assertEqual({"Droid Sans Fallback Regular"}, drawn)

    def test_accented_capitals_are_not_clipped(self):
        for index, text in enumerate(("Compañía Ñandú", "Mundo")):
            with fitz.open() as document:
                document.new_page().insert_text((72, 72 if index else 20), text, fontsize=16)
                document.save(self.root / "acento.pdf")
            target = self.root / f"acento{index}.pdf"
            PDFEditScript().apply(self.root / "acento.pdf", target, [{"action": "replace_text", "find": text, "replace": "ÑÁÉ"}])
            with fitz.open(target) as document:
                baseline = 72 if index else 20
                pixmap = document[0].get_pixmap(dpi=288, clip=(60, 0, 200, baseline + 8), alpha=False)
                rows = [y for y in range(pixmap.height) if min(pixmap.samples[y * pixmap.stride:(y + 1) * pixmap.stride]) < 100]
                # Una mayúscula de 16 pt con tilde mide unos 14,5 pt sobre la línea base.
                self.assertGreater(baseline - rows[0] / 4, 14)

    def test_bookmarks_follow_their_pages(self):
        document, _ = self.edit(
            {"action": "bookmarks", "items": [{"title": "Inicio", "page": 1}, {"title": "Detalle", "page": 3, "level": 2}, {"title": "Fuera", "page": 2}]},
            {"action": "delete_pages", "pages": "2"},
        )
        self.assertEqual(document.get_toc(), [[1, "Inicio", 1], [2, "Detalle", 2]])
        self.assertEqual(inspect_for_agent(self.root / "resultado.pdf")["bookmarks"][1], {"title": "Detalle", "page": 2, "level": 2})
        for items in ([{"title": "A", "page": 1, "level": 2}], [{"title": "", "page": 1}], [{"title": "A", "page": 9}]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                PDFEditScript().apply(self.pdf, self.root / "x.pdf", [{"action": "bookmarks", "items": items}])

    def test_long_replacement_reflows_the_paragraph(self):
        target, _ = self.edit({"action": "replace_text", "find": "ACME", "replace": "Everend Utensils Sociedad Limitada"})
        with fitz.open(target) as document:
            text = " ".join(document[0].get_text().replace("\xa0", " ").split())
        self.assertIn("Contrato con Everend Utensils Sociedad Limitada por 1000 euros Linea vecina que debe quedarse", text)

    def test_redaction_removes_text_and_spares_neighbours(self):
        document, _ = self.edit(
            {"action": "replace_text", "find": "Clave secreta", "replace": "Referencia"},
            {"action": "redact", "find": "ZX-81"},
            {"action": "redact", "find": "ACME"},
        )
        raw = "".join(page.get_text() for page in document)
        self.assertNotIn("ZX-81", raw)
        self.assertNotIn("ACME", raw)
        self.assertIn("Referencia", raw)
        self.assertIn("Linea vecina que debe quedarse", raw)

    @unittest.skipUnless(Path("C:/Windows/Fonts/arial.ttf").exists(), "Falta Arial")
    def test_the_hyphen_of_arial_is_found(self):
        """Esta fuente devuelve el guion como guion opcional: sin esto, la censura no encontraba el número."""
        with fitz.open() as document:
            page = document.new_page()
            for index, line in enumerate(["Llama al 999-888-777 hoy", "Factura F001-0001234 pagada"]):
                page.insert_text((60, 80 + index * 60), line, fontname="ar", fontfile="C:/Windows/Fonts/arial.ttf")
            self.assertIn("999\u00ad888", page.get_text())
            document.save(self.root / "guiones.pdf")
        target = self.root / "resultado.pdf"
        PDFEditScript().apply(self.root / "guiones.pdf", target, [
            {"action": "redact", "find": "999-888-777"},
            {"action": "replace_text", "find": "F001-0001234", "replace": "F002-0009876"},
        ])
        with fitz.open(target) as document:
            text = document[0].get_text().replace("\u00ad", "-").replace("\xa0", " ")
        self.assertNotIn("888", text)
        self.assertIn("Llama al", text)
        self.assertIn("Factura F002-0009876 pagada", text)

    def test_redaction_without_matches_fails_instead_of_pretending(self):
        with self.assertRaisesRegex(ValueError, "no se encontró"):
            self.edit({"action": "redact", "find": "inexistente"})
        self.assertFalse((self.root / "resultado.pdf").exists())

    def test_pages_forms_and_annotations(self):
        logo = self.root / "logo.png"
        Image.new("RGB", (30, 30), "red").save(logo)
        document, report = self.edit(
            {"action": "fill_form", "fields": {"nombre": "Ada", "acepto": True}},
            {"action": "highlight", "find": "euros"},
            {"action": "add_link", "find": "Contrato", "url": "https://example.com"},
            {"action": "add_text", "page": 2, "x": 72, "y": 120, "text": "Texto añadido"},
            {"action": "add_image", "page": 3, "x": 100, "y": 200, "width": 40, "height": 40, "image_path": str(logo)},
            {"action": "add_note", "page": 1, "x": 300, "y": 72, "text": "Revisar"},
            {"action": "rotate_pages", "pages": "2", "degrees": 90},
            {"action": "arrange_pages", "order": [3, 1, 2]},
            {"action": "document", "page_numbers": True, "title": "Nuevo"},
        )
        self.assertEqual(report["warnings"], [])
        self.assertIn("Tercera", document[0].get_text())
        self.assertEqual(len(document[0].get_images()), 1)
        self.assertEqual({widget.field_name: widget.field_value for widget in document[1].widgets()}, {"nombre": "Ada", "acepto": "Yes"})
        self.assertEqual({annotation.type[1] for annotation in document[1].annots()}, {"Highlight", "Text"})
        self.assertEqual(document[1].get_links()[0]["uri"], "https://example.com")
        self.assertIn("Texto añadido", document[2].get_text())
        self.assertEqual(document[2].rotation, 90)
        self.assertEqual(document.metadata["title"], "Nuevo")

    def test_missing_text_is_reported(self):
        _, report = self.edit({"action": "replace_text", "find": "nada", "replace": "x"})
        self.assertEqual(report["edits"][0]["matches"], 0)
        self.assertEqual(len(report["warnings"]), 1)

    def test_validation_messages_say_how_to_fix_the_call(self):
        cases = (
            ([], "al menos una"),
            ([{"action": "borrar"}], "replace_text"),
            ([{"action": "add_text", "text": "x"}], "page"),
            ([{"action": "highlight", "find": "x", "colour": "#ffffff"}], "colour"),
            ([{"action": "rotate_pages", "degrees": 45}], "90"),
            ([{"action": "highlight", "find": "x", "color": "rojo"}], "#rrggbb"),
        )
        for edits, expected in cases:
            with self.assertRaisesRegex(ValueError, expected):
                PDFEditScript.validate(edits)
        for edits in ([{"action": "delete_pages", "pages": "1-3"}], [{"action": "fill_form", "fields": {"otro": "x"}}],
                      [{"action": "add_note", "page": 9, "x": 1, "y": 1, "text": "x"}]):
            with self.assertRaises(ValueError):
                self.edit(*edits)

    def test_inspection_is_paged(self):
        details = inspect_for_agent(self.pdf, max_chars=100)
        self.assertEqual(details["page_count"], 3)
        self.assertEqual(details["next_page"], 2)
        self.assertEqual([field["name"] for field in details["form_fields"]], ["nombre", "acepto"])


class McpTests(TemporaryCase):
    def setUp(self):
        super().setUp()
        self.store = JobStore(self.root / "jobs.sqlite3")
        self.docs = self.root / "docs"
        self.docs.mkdir()
        self.files = [sample(self.docs / f"{name}.pdf") for name in ("uno", "dos")]
        self.store.add_approved_folder(self.docs)
        original = self.store.enqueue
        self.store.enqueue = lambda *args: original(*args[:5], self.root / "out", True)
        self.server, self.manager = create_server(self.store)
        self.addCleanup(self.manager.shutdown)
        self.handler = self.server.get_request_handler("tools/call").handler

    def call(self, name, **arguments):
        result = asyncio.run(self.handler(None, SimpleNamespace(name=name, arguments=arguments)))
        self.assertEqual(json.loads(result.content[0].text) if isinstance(json.loads(result.content[0].text), dict) else None,
                         result.structured_content if isinstance(json.loads(result.content[0].text), dict) else None)
        return result

    def test_folder_batch_returns_results_in_one_call(self):
        result = self.call("run_extract_text", input_folder=str(self.docs), pattern="*.pdf")
        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["status"], "completed")
        self.assertEqual(len(result.structured_content["output_files"]), 2)

    def test_partial_failure_is_visible(self):
        (self.docs / "roto.pdf").write_bytes(b"x")
        payload = self.call("run_extract_text", input_folder=str(self.docs)).structured_content
        self.assertEqual(payload["status"], "completed")
        self.assertEqual([Path(item["input"]).name for item in payload["failed_files"]], ["roto.pdf"])

    def test_async_flow_with_wait_for_job(self):
        queued = self.call("run_pdf_to_images", input_files=[str(self.files[0])], wait_seconds=0).structured_content
        self.assertIn("wait_for_job", queued.get("next_step", "wait_for_job"))
        done = self.call("wait_for_job", job_id=queued["job_id"]).structured_content
        self.assertEqual((done["status"], len(done["output_files"])), ("completed", 3))

    def test_edit_and_inspect(self):
        self.assertEqual(self.call("inspect_pdf", path=str(self.files[0])).structured_content["page_count"], 3)
        payload = self.call("run_edit_pdf", input_files=[str(path) for path in self.files],
                            edits=[{"action": "replace_text", "find": "ACME", "replace": "Everend"}]).structured_content
        self.assertEqual(len(payload["output_files"]), 2)
        self.assertEqual(payload["details"][0]["edits"][0]["matches"], 2)

    def test_password_is_never_written_to_the_history(self):
        secret = "clave-muy-secreta"
        original = self.store.enqueue
        owners = []
        self.store.enqueue = lambda *args: (owners.append(args[7]), original(*args))[1]
        result = self.call("run_protect_pdf", input_files=[str(self.files[0])], password=secret)
        self.assertEqual(result.structured_content["status"], "completed")
        self.assertEqual(owners, [os.getpid()])
        self.assertNotIn(secret, json.dumps(self.store.list_jobs()))
        for path in self.root.glob("jobs.sqlite3*"):
            self.assertNotIn(secret.encode(), path.read_bytes())
        locked = result.structured_content["output_files"][0]
        with fitz.open(locked) as document:
            self.assertTrue(document.authenticate(secret))
        self.store.add_approved_folder(Path(locked).parent)
        wrong = self.call("run_unlock_pdf", input_files=[locked], password="otra")
        self.assertTrue(wrong.is_error)
        self.assertIn("no es correcta", wrong.structured_content["error"])
        self.assertFalse(self.call("run_unlock_pdf", input_files=[locked], password=secret).is_error)

    def test_compare_returns_the_differences(self):
        changed = self.call("run_edit_pdf", input_files=[str(self.files[0])], edits=[{"action": "replace_text", "find": "1000", "replace": "2000"}])
        self.store.add_approved_folder(self.root / "out")
        result = self.call("run_compare_pdfs", input_files=[str(self.files[0]), changed.structured_content["output_files"][0]], wait_seconds=30)
        comparison = result.structured_content["comparison"]
        self.assertEqual([(item["before"], item["after"]) for item in comparison["differences"]], [("1000", "2000")])
        self.assertTrue(self.call("run_compare_pdfs", input_files=[str(self.files[0])]).is_error)

    def test_nothing_outside_approved_folders(self):
        logo = self.root / "logo.png"
        Image.new("RGB", (5, 5)).save(logo)
        image = {"action": "add_image", "page": 1, "x": 1, "y": 1, "width": 9, "height": 9, "image_path": str(logo)}
        attempts = (
            ("run_extract_text", {"input_files": [str(self.pdf)]}),
            ("run_extract_text", {"input_folder": str(self.root)}),
            ("run_extract_text", {"input_folder": str(self.docs), "pattern": "../*.pdf"}),
            ("inspect_pdf", {"path": str(self.pdf)}),
            ("run_edit_pdf", {"input_files": [str(self.files[0])], "edits": [image]}),
        )
        for name, arguments in attempts:
            result = self.call(name, **arguments)
            self.assertTrue(result.is_error, name)
        self.assertEqual(self.store.list_jobs(), [])
        self.assertIn("next_step", self.call(*attempts[0][:1], **attempts[0][1]).structured_content)

    def test_catalog_is_consistent(self):
        tools = {tool["name"]: tool for tool in all_mcp_tools()}
        self.assertNotIn("run_pdf_editor", tools)
        for tool in tools.values():
            schema = tool["input_schema"]
            self.assertLessEqual(set(schema.get("required", [])), set(schema["properties"]), tool["name"])
        self.assertEqual(set(tools["run_edit_pdf"]["input_schema"]["properties"]["edits"]["items"]["properties"]["action"]["enum"]), set(ACTIONS))


class CliTests(TemporaryCase):
    def run_cli(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = cli([*arguments, "--json"])
        return code, json.loads(output.getvalue())

    def test_run_batch_and_exit_codes(self):
        code, payload = self.run_cli("run", "extract_text", str(self.root), "--output", str(self.root / "out"))
        self.assertEqual((code, len(payload["output_files"])), (0, 1))
        (self.root / "roto.pdf").write_bytes(b"x")
        self.assertEqual(self.run_cli("run", "extract_text", str(self.root), "--output", str(self.root / "out"))[0], 3)
        self.assertEqual(self.run_cli("run", "extract_text", str(self.root / "roto.pdf"), "--output", str(self.root / "out"))[0], 1)
        self.assertEqual(self.run_cli("run", "nada")[0], 2)
        self.assertEqual(self.run_cli("run", "extract_images", str(self.pdf), "--set", "min_size=grande")[0], 2)

    def test_edit_from_file(self):
        script = self.root / "cambios.json"
        script.write_text(json.dumps([{"action": "delete_pages", "pages": "2-3"}]), encoding="utf-8")
        code, payload = self.run_cli("run", "edit_pdf", str(self.pdf), "--params", str(script), "--output", str(self.root / "out"))
        self.assertEqual(code, 0, payload)
        with fitz.open(payload["output_files"][0]) as document:
            self.assertEqual(document.page_count, 1)

    def test_discovery(self):
        operations = {item["operation_id"] for item in self.run_cli("tools")[1]["operations"]}
        self.assertIn("edit_pdf", operations)
        self.assertNotIn("pdf_editor", operations)
        self.assertIn("min_size", self.run_cli("describe", "extract_images")[1]["parameters"]["properties"])


class ProcessTests(unittest.TestCase):
    def test_process_check_does_not_disturb_the_process(self):
        child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        try:
            self.assertTrue(_process_exists(child.pid))
            self.assertIsNone(child.poll())
        finally:
            child.communicate(b"\n", timeout=10)
        self.assertFalse(_process_exists(child.pid))
        self.assertTrue(_process_exists(os.getpid()))


if __name__ == "__main__":
    unittest.main()
