"""Ordenar y renombrar: datos reconocidos, copias con el nombre nuevo y cambio de los originales que se puede deshacer."""

import asyncio
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fitz

from rename_samples import BUYER, PERSON, SAMPLES, SELLER, sample, scanned
from src.agent_cli import main as cli
from src.bridge.cli import BridgeServer
from src.core.job_queue import JobStore
from src.core.models import OperationRequest
from src.core.operation_registry import OperationRegistry
from src.core.operation_service import OperationService
from src.core.plans import plan_operation
from src.mcp.server import all_mcp_tools, create_server
from src.processors.document_facts import OcrReader, OcrUnavailable, Segment, find_facts, read_facts, valid_ruc
from src.processors.ocr_engine import OcrWord
from src.processors.rename_journal import RenameJournal
from src.utils.file_manager import OutputManager


EXPECTED = {
    "factura": ("invoice", "2024-03-05 Factura F001-00012345 COMERCIAL EJEMPLO ANDINO S.A.C"),
    "boleta": ("receipt", "2023-11-17 Boleta B002-778 BODEGA INVENTADA E.I.R.L"),
    "honorarios": ("receipt", "2024-09-09 Recibo por honorarios E001-45 BRUNO FICTICIO EJEMPLO"),
    "contrato": ("contract", "2025-01-15 Contrato Comercial Ejemplo Andino S.A.C"),
    "constancia": ("certificate", "2024-07-03 Constancia UNIVERSIDAD INVENTADA DEL SUR"),
    "estado": ("statement", "2024-06-30 Estado de cuenta BCP"),
    "carta": ("letter", "2024-02-20 Carta"),
    "invoice": ("invoice", "2024-03-04 Invoice INV-2024-0042 Example Widgets Ltd"),
    "receipt": ("receipt", "2024-08-09 Receipt 8831 Example Coffee LLC"),
    "agreement": ("contract", "agreement"),
    "nada": ("other", "nada"),
}


def no_ocr(_language):
    raise OcrUnavailable("no hay")


class TemporaryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.docs = self.root / "docs"
        self.docs.mkdir()

    def run_copy(self, files, **params):
        return OperationService(OutputManager(self.root / "out")).run(OperationRequest("rename_by_content", files, params, self.root / "out"))


class FactTests(TemporaryCase):
    def test_types_and_names(self):
        self.assertEqual(set(EXPECTED), set(SAMPLES))
        plan = plan_operation("rename_by_content", [sample(self.docs, key) for key in EXPECTED], {})
        for item, (key, (kind, name)) in zip(plan["items"], EXPECTED.items()):
            with self.subTest(key=key):
                self.assertEqual((item["facts"]["kind"], item["name"]), (kind, name))
                self.assertEqual(item["keep"], name == key)

    @unittest.skipUnless(Path("C:/Windows/Fonts/arial.ttf").exists(), "Falta Arial")
    def test_the_hyphen_of_arial(self):
        """Esta fuente devuelve el guion como guion opcional, que no se ve."""
        path = self.docs / "scan.pdf"
        with fitz.open() as document:
            page = document.new_page()
            for index, line in enumerate(["COMERCIAL EJEMPLO ANDINO S.A.C.", "FACTURA ELECTRÓNICA", "F001-00001234", "Fecha de emisión: 14/02/2026"]):
                page.insert_text((60, 70 + index * 22), line, fontname="ar", fontfile="C:/Windows/Fonts/arial.ttf")
            self.assertIn("F001\u00ad", page.get_text())
            document.save(path)
        self.assertEqual(read_facts(path, OcrReader(no_ocr)).number.value, "F001-00001234")

    def test_the_customer_is_not_the_issuer(self):
        for key, ruc in (("factura", SELLER), ("honorarios", PERSON)):
            facts = read_facts(sample(self.docs, key), OcrReader())
            self.assertEqual((facts.ruc.value, facts.ruc.confidence), (ruc, "high"))
        self.assertTrue(valid_ruc(BUYER))
        self.assertFalse(valid_ruc(BUYER[:-1] + str((int(BUYER[-1]) + 1) % 10)))

    def test_a_date_with_two_readings_is_not_used(self):
        facts = read_facts(sample(self.docs, "agreement"), OcrReader())
        self.assertEqual((facts.date.confidence, facts.reliable("date"), facts.notes), ("low", "", ["ambiguous_date"]))

    def test_references_are_not_the_number(self):
        lines = ["NOTA DE CRÉDITO ELECTRÓNICA", "FC01-15", "Documento que modifica: F001-900", "Fecha de emisión: 31/12/2023"]
        facts = find_facts([Segment(text, 50, 50 + 20 * index, 300, 60 + 20 * index) for index, text in enumerate(lines)])
        self.assertEqual((facts.type.value, facts.number.value, facts.date.value), ("Nota de crédito", "FC01-15", "2023-12-31"))

    def test_scans(self):
        path = scanned(sample(self.docs, "factura"), self.docs / "escaneo.pdf")

        class Engine:
            max_dimension = 10000

            def __init__(self, _language):
                pass

            def recognize(self, _image):
                zoom = 300 / 72
                return [OcrWord(text.replace("F001", "FOOI"), int(x * zoom), int((y - 9) * zoom), int(len(text) * 5 * zoom), int(10 * zoom), line)
                        for line, (x, y, text, *_) in enumerate(SAMPLES["factura"])]

            def close(self):
                pass

        facts = read_facts(path, OcrReader(factory=Engine))
        self.assertEqual((facts.source, facts.number.value, facts.number.confidence), ("ocr", "F001-00012345", "medium"))
        facts = read_facts(path, OcrReader(factory=no_ocr))
        self.assertEqual((facts.source, facts.notes), ("none", ["ocr_unavailable"]))


class CopyTests(TemporaryCase):
    def test_copies_with_folders_and_without_touching_the_originals(self):
        files = [sample(self.docs, "factura"), sample(self.docs, "factura", "otra"), sample(self.docs, "nada")]
        before = {path: path.read_bytes() for path in files}
        result = self.run_copy(files, folders="year", name_pattern="{tipo} {number} - {original}")
        base = result.output_files[0].parents[1]
        self.assertEqual([path.relative_to(base).as_posix() for path in result.output_files],
                         ["2024/Factura F001-00012345 - factura.pdf", "2024/Factura F001-00012345 - otra.pdf", "Sin fecha/nada.pdf"])
        self.assertEqual({path: path.read_bytes() for path in files}, before)
        self.assertIn("conservar el nombre", result.metadata["items"][2]["note"])

    def test_the_proposal_matches_the_copies(self):
        files = [sample(self.docs, "boleta"), sample(self.docs, "boleta", "repetida")]
        plan = plan_operation("rename_by_content", files, {})
        self.assertFalse((self.root / "out").exists())
        self.assertEqual([f"{item['name']}.pdf" for item in plan["items"]], [path.name for path in self.run_copy(files).output_files])

    def test_chosen_names_and_skipped_files(self):
        files = [sample(self.docs, "factura"), sample(self.docs, "carta"), sample(self.docs, "nada")]
        result = self.run_copy(files, names={str(files[0]): "Compras/Sillas: marzo.pdf", "carta.pdf": "CON"}, skip=[str(files[2])])
        self.assertEqual([path.name for path in result.output_files], ["Sillas- marzo.pdf", "_CON.pdf"])
        self.assertEqual(result.output_files[0].parent.name, "Compras")
        for params in ({"names": {"ajeno.pdf": "x"}}, {"names": {"carta.pdf": "a/b/c"}}, {"names": {"carta.pdf": "../fuera"}}, {"names": {"carta.pdf": ""}},
                       {"name_pattern": "{precio}"}, {"folders": "mes"}, {"skip": [str(path) for path in files]}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.run_copy(files, **params)

    def test_one_failure_does_not_stop_the_others(self):
        broken = self.docs / "roto.pdf"
        broken.write_bytes(b"x")
        protected = self.docs / "clave.pdf"
        with fitz.open(str(sample(self.docs, "carta"))) as document:
            document.save(str(protected), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="prueba", owner_pw="prueba")
        files = [broken, protected, sample(self.docs, "carta")]
        plan = plan_operation("rename_by_content", files, {})
        self.assertTrue(plan["items"][0]["error"])
        self.assertEqual((plan["items"][1]["name"], plan["items"][1]["notes"][0]["code"]), ("clave", "protected"))
        result = self.run_copy(files)
        self.assertEqual([item["status"] for item in result.metadata["items"]], ["failed", "completed", "completed"])


class JournalTests(TemporaryCase):
    def setUp(self):
        super().setUp()
        self.journal = RenameJournal(self.root / "datos")
        self.files = [self.docs / f"{name}.pdf" for name in ("a", "b", "c")]
        for path in self.files:
            path.write_bytes(path.stem.encode())

    def items(self, *names):
        return [{"path": str(path), "name": name} for path, name in zip(self.files, names)]

    def names(self):
        return {path.name: path.read_bytes().decode() for path in self.docs.iterdir()}

    def test_rename_and_undo_after_restarting(self):
        result = self.journal.apply(self.items("Uno", "Dos", "C"))
        self.assertEqual((result["renamed"], self.names()), (3, {"Uno.pdf": "a", "Dos.pdf": "b", "C.pdf": "c"}))
        again = RenameJournal(self.root / "datos")
        self.assertEqual([(entry["rename_id"], entry["count"]) for entry in again.list()], [(result["rename_id"], 3)])
        self.assertEqual(again.undo(result["rename_id"])["restored"], 3)
        self.assertEqual((self.names(), again.list()), ({"a.pdf": "a", "b.pdf": "b", "c.pdf": "c"}, []))
        with self.assertRaises(ValueError):
            again.undo(result["rename_id"])

    def test_nothing_is_ever_replaced(self):
        result = self.journal.apply(self.items("b", "Igual", "Igual"))
        self.assertEqual([(entry["problem"] or {}).get("code") for entry in result["items"]], ["taken", None, "taken"])
        self.assertEqual(self.names(), {"a.pdf": "a", "Igual.pdf": "b", "c.pdf": "c"})

    def test_a_name_taken_in_the_last_moment(self):
        with patch.object(RenameJournal, "check", return_value=[{"path": str(self.files[0]), "target": str(self.files[1]), "from": "a.pdf", "to": "b.pdf", "problem": None}]):
            result = self.journal.apply(self.items("b"))
        self.assertEqual((result["renamed"], result["rename_id"], result["items"][0]["problem"]["code"]), (0, None, "taken"))
        self.assertEqual((self.names(), self.journal.list()), ({"a.pdf": "a", "b.pdf": "b", "c.pdf": "c"}, []))

    def test_undo_refuses_what_changed(self):
        identifier = self.journal.apply(self.items("Uno", "Dos", "Tres"))["rename_id"]
        (self.docs / "Uno.pdf").write_bytes(b"otro contenido")
        (self.docs / "b.pdf").write_bytes(b"nuevo")
        result = self.journal.undo(identifier)
        self.assertEqual({entry["from"]: (entry["problem"] or {}).get("code") for entry in result["items"]}, {"Uno.pdf": "changed", "Dos.pdf": "taken", "Tres.pdf": None})
        self.assertEqual(self.names(), {"Uno.pdf": "otro contenido", "b.pdf": "nuevo", "Dos.pdf": "b", "c.pdf": "c"})
        (self.docs / "b.pdf").unlink()
        self.assertEqual(self.journal.undo(result["rename_id"])["restored"], 1)

    def test_an_interrupted_change_can_be_undone(self):
        real = os.rename
        calls = []

        def stop(source, target):
            if calls:
                raise KeyboardInterrupt
            calls.append(target)
            real(source, target)

        with patch("src.processors.rename_journal.rename_new", side_effect=stop), self.assertRaises(KeyboardInterrupt):
            self.journal.apply(self.items("Uno", "Dos", "Tres"))
        entry = RenameJournal(self.root / "datos").list()[0]
        self.assertIsNone(self.journal.undo(entry["rename_id"])["rename_id"])
        self.assertEqual(self.names(), {"a.pdf": "a", "b.pdf": "b", "c.pdf": "c"})

    def test_bad_input(self):
        checked = self.journal.check([{"path": str(self.docs / "no.pdf"), "name": "x"}, {"path": str(self.files[0]), "name": " "}, {"path": str(self.files[1]), "name": "b.pdf"}, {"path": "b.pdf", "name": "x"}])
        self.assertEqual([entry["problem"]["code"] for entry in checked], ["missing", "invalid", "same", "missing"])
        for identifier in ("", "../x", "0" * 32):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                self.journal.undo(identifier)


class AgentTests(TemporaryCase):
    def test_agents_can_only_copy(self):
        self.assertFalse([item.operation_id for item in OperationRegistry.all() if "rename" in item.operation_id and item.operation_id != "rename_by_content"])
        tools = [tool for tool in all_mcp_tools() if "rename" in json.dumps(tool, ensure_ascii=False)]
        self.assertEqual([tool["name"] for tool in tools], ["run_rename_by_content"])
        self.assertEqual(set(tools[0]["input_schema"]["properties"]) & {"in_place", "rename", "original"}, set())
        source = Path(__file__).parents[1] / "src"
        for name in ("mcp/server.py", "agent_cli.py", "core/job_queue.py", "core/operation_service.py"):
            self.assertNotIn("rename_journal", (source / name).read_text(encoding="utf-8"))

    def test_mcp_and_command_line(self):
        path = sample(self.docs, "factura")
        store = JobStore(self.root / "jobs.sqlite3")
        store.add_approved_folder(self.docs)
        original = store.enqueue
        store.enqueue = lambda *args: original(*args[:5], self.root / "out", True)
        server, manager = create_server(store)
        self.addCleanup(manager.shutdown)
        handler = server.get_request_handler("tools/call").handler

        def call(**arguments):
            return asyncio.run(handler(None, SimpleNamespace(name="run_rename_by_content", arguments={"input_files": [str(path)], **arguments}))).structured_content

        preview = call(preview_only=True)
        self.assertEqual((preview["output_files"], preview["plan"]["items"][0]["name"]), ([], EXPECTED["factura"][1]))
        self.assertNotIn(SELLER, json.dumps(store.list_jobs()))
        self.assertEqual(Path(call(names={str(path): "2024/Sillas"})["output_files"][0]).name, "Sillas.pdf")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = cli(["run", "rename_by_content", str(path), "--set", "folders=issuer", "--output", str(self.root / "cli"), "--json"])
        self.assertEqual((code, Path(json.loads(output.getvalue())["output_files"][0]).parent.name), (0, "COMERCIAL EJEMPLO ANDINO S.A.C"))
        self.assertTrue(path.exists())

    def test_bridge_commands(self):
        path = sample(self.docs, "carta")
        replies = []
        server = BridgeServer.__new__(BridgeServer)
        server.emit = replies.append
        with patch("src.bridge.cli.RenameJournal", lambda: RenameJournal(self.root / "datos")):
            server._rename("check_renames", {"items": [{"path": str(path), "name": "Nueva"}]}, "1")
            self.assertTrue(path.exists())
            server._rename("rename_files", {"items": [{"path": str(path), "name": "Nueva"}]}, "2")
            self.assertTrue((self.docs / "Nueva.pdf").exists())
            server._rename("list_renames", {}, "3")
            server._rename("undo_rename", {"rename_id": replies[2]["renames"][0]["rename_id"]}, "4")
            server._rename("undo_rename", {"rename_id": "x"}, "5")
        self.assertTrue(path.exists())
        self.assertEqual([reply["ok"] for reply in replies], [True, True, True, True, False])


if __name__ == "__main__":
    unittest.main()
