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
