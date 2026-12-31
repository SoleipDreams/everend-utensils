"""Signatures: review, what an edit does to them, and signing. Certificates are created for each run and thrown away."""

from __future__ import annotations

import datetime
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from PIL import Image
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.pdf_utils.reader import PdfFileReader
from pyhanko.sign import fields, signers, timestamps
from pyhanko.sign.validation import validate_pdf_signature
from pyhanko_certvalidator import ValidationContext

from src.core.models import OperationRequest
from src.core.operation_service import OperationService
from src.processors import pdf_signature
from src.processors.pdf_edit_script import inspect_for_agent
from src.processors.pdf_editor_processor import PDFEditorProcessor
from src.processors.pdf_tools import PDFTools
from src.utils.file_manager import OutputManager

PASSWORD = "clave-de-prueba"
_shared: tempfile.TemporaryDirectory
_guards: list = []


def _certificate(name: str, start: int = -1, end: int = 30, signs: bool = True) -> Path:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + datetime.timedelta(days=start)).not_valid_after(now + datetime.timedelta(days=end))
        .add_extension(x509.KeyUsage(signs, signs, not signs, False, False, False, False, False, False), True)
        .sign(key, hashes.SHA256())
    )
    path = Path(_shared.name) / f"{abs(hash((name, start, end, signs)))}.p12"
    path.write_bytes(pkcs12.serialize_key_and_certificates(b"t", key, certificate, None, serialization.BestAvailableEncryption(PASSWORD.encode())))
    return path


def setUpModule():
    global _shared, ANA, BETO
    _shared = tempfile.TemporaryDirectory(prefix="everend-certificates-")
    # Neither the system certificates nor the network may be needed for any of this.
    for target in ("oscrypto.trust_list.get_list", "socket.create_connection"):
        guard = mock.patch(target, side_effect=AssertionError(f"{target} must not be used"))
        guard.start()
        _guards.append(guard)
    ANA, BETO = _certificate("Ana Peña"), _certificate("Beto 山田")


def tearDownModule():
    for guard in _guards:
        guard.stop()
    _shared.cleanup()


def _statuses(path: Path, password: str = "") -> dict[str, tuple[bool, bool]]:
    """What pyHanko says by itself, without going through the module under test."""
    with path.open("rb") as source:
        reader = PdfFileReader(source, strict=False)
        if password:
            reader.decrypt(password)
        result = {}
        for item in reader.embedded_signatures:
            status = validate_pdf_signature(item, ValidationContext(trust_roots=[item.signer_cert], allow_fetching=False))
            result[item.field_name] = (status.intact and status.valid, status.bottom_line)
        return result


class SignatureCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="everend-signature-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.processor = PDFEditorProcessor()
        self.count = 0

    def _path(self, name: str = "") -> Path:
        self.count += 1
        return self.root / f"{name or 'salida'}-{self.count}.pdf"

    def _pdf(self, pages: int = 2, prepare=None, **options) -> Path:
        path = self._path("origen")
        with pymupdf.open() as document:
            for number in range(pages):
                document.new_page(width=400, height=500).insert_text((50, 50), f"Pagina {number + 1}")
            if prepare:
                prepare(document)
            document.save(path, **options)
        return path

    def _manifest(self, source: Path, objects=(), password: str = "", options=None, forms: bool = True, **changes) -> dict:
        details = self.processor.inspect(source, password)
        # The interface sends every field back, also the ones nobody touched.
        existing = [{
            "id": f"field-{index}", "page_id": f"source-{field['page_index']}", "type": "form_field", "z_index": index, "bounds": field["bounds"], "style": {},
            "payload": {"existing": True, "name": field["name"], "value": field["value"] or "", "help": field["help"], "required": field["required"], "read_only": field["read_only"]},
        } for index, field in enumerate(details["forms"])] if forms else []
        return {
            "schema_version": 1, "source": {"path": str(source), "fingerprint": details["fingerprint"]},
            "pages": [{**page, "kind": "source"} for page in details["pages"]], "objects": [*existing, *objects],
            "document_operations": {}, "export_options": options or {}, **changes,
        }

    @staticmethod
    def _signature(certificate: Path, **settings) -> dict:
        return {"enabled": True, "certificate_path": str(certificate), "password": PASSWORD, "visible": True, **settings}

    def _export(self, source: Path, manifest: dict | None = None, signature: dict | None = None, password: str = "") -> Path:
        output = self._path()
        self.result = self.processor.export(source, output, manifest or self._manifest(source, password=password), password=password, signature=signature)
        return output

    def _signed(self, source: Path | None = None, certificate: Path | None = None, **settings) -> Path:
        source = source or self._pdf()
        return self._export(source, signature=self._signature(certificate or ANA, **{"field_name": "Ana", **settings}))

    def _certified(self, level: fields.MDPPerm, source: Path | None = None) -> Path:
        output = self._path("certificado")
        signer = signers.SimpleSigner.load_pkcs12(str(ANA), passphrase=PASSWORD.encode())
        with (source or self._pdf()).open("rb") as original, output.open("wb") as target:
            signers.sign_pdf(IncrementalPdfFileWriter(original), signers.PdfSignatureMetadata(field_name="Ana", certify=True, docmdp_permissions=level), signer=signer, output=target)
        return output


TEXT = {"id": "nuevo", "page_id": "source-0", "type": "text", "z_index": 9, "bounds": {"x": 50, "y": 200, "width": 200, "height": 30},
        "style": {"font_size": 12, "color": "#ff0000"}, "payload": {"text": "AGREGADO"}}


def _text_field(document):
    for name, kind, y in (("Nombre", pymupdf.PDF_WIDGET_TYPE_TEXT, 100), ("Acepta", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, 140)):
        widget = pymupdf.Widget()
        widget.field_name, widget.field_type, widget.rect = name, kind, pymupdf.Rect(50, y, 200 if y == 100 else 70, y + 20)
        document[0].add_widget(widget)


def _empty_signature(document):
    widget = pymupdf.Widget()
    widget.field_name, widget.field_type, widget.rect = "Cliente", pymupdf.PDF_WIDGET_TYPE_SIGNATURE, pymupdf.Rect(200, 400, 380, 450)
    document[0].add_widget(widget)


class EditingSignedDocuments(SignatureCase):
    def test_an_edit_asks_before_invalidating_signatures(self):
        signed = self._signed()
        output = self._path()
        with self.assertRaises(pdf_signature.SignaturesAffectedError) as raised:
            self.processor.export(signed, output, self._manifest(signed, [TEXT]))
        self.assertIn("Ana Peña", str(raised.exception))
        self.assertFalse(output.exists())

    def test_removing_leaves_no_trace_of_the_signature(self):
        signed = self._signed()
        for options in ({}, {"optimize": False}, {"flatten_forms": True}):
            with self.subTest(options=options):
                output = self._export(signed, self._manifest(signed, [TEXT], options={**options, "signatures": "remove"}))
                self.assertEqual([item["signer"] for item in self.result["removed_signatures"]], ["Ana Peña"])
                self.assertIn("Ana Peña", self.result["warnings"][0])
                self.assertEqual(self.processor.inspect(output)["signatures"], [])
                self.assertNotIn(b"ByteRange", output.read_bytes())
                with pymupdf.open(output) as document:
                    text = document[0].get_text()
                    self.assertLess(document.get_sigflags(), 1)
                self.assertIn("AGREGADO", text)
                self.assertNotIn("Firmado", text)
        self.assertEqual(_statuses(signed), {"Ana": (True, True)})

    def test_remove_and_sign_again_with_the_own_certificate(self):
        signed = self._signed()
        output = self._export(signed, self._manifest(signed, [TEXT], options={"signatures": "remove"}), self._signature(BETO, field_name="Beto"))
        self.assertEqual(_statuses(output), {"Beto": (True, True)})
        self.assertEqual([item["signer"] for item in self.processor.inspect(output)["signatures"]], ["Beto 山田"])

    def test_nothing_edited_keeps_the_file_as_it_is(self):
        for settings in ({}, {"visible": False}):
            signed = self._signed(**settings)
            output = self._export(signed)
            self.assertEqual(output.read_bytes(), signed.read_bytes())
            self.assertEqual(self.result["kept_signatures"], 1)

    def test_filling_a_field_keeps_the_signature(self):
        signed = self._signed(self._pdf(prepare=_text_field))
        manifest = self._manifest(signed)
        for item in manifest["objects"]:
            item["payload"]["value"] = {"Nombre": "Íñigo", "Acepta": "Yes"}.get(item["payload"]["name"], item["payload"]["value"])
        output = self._export(signed, manifest)
        self.assertEqual(_statuses(output), {"Ana": (True, True)})
        details = self.processor.inspect(output)
        self.assertEqual({field["name"]: field["value"] for field in details["forms"] if field["name"] != "Ana"}, {"Nombre": "Íñigo", "Acepta": "Yes"})
        self.assertEqual(details["signatures"][0]["status"], "extended")
        with pymupdf.open(output) as document:
            before = document[0].get_pixmap(clip=(52, 102, 198, 118)).samples
            self.assertLess(min(before), 128)
            self.assertLess(min(document[0].get_pixmap(clip=(52, 142, 68, 158)).samples), 128)

    def test_filling_a_document_that_admits_no_changes_asks_first(self):
        certified = self._certified(fields.MDPPerm.NO_CHANGES, self._pdf(prepare=_text_field))
        manifest = self._manifest(certified)
        next(item for item in manifest["objects"] if item["payload"]["name"] == "Nombre")["payload"]["value"] = "Luz"
        self.assertEqual(len(self.processor.check_signatures(certified, manifest)["affected"]), 1)
        with self.assertRaises(pdf_signature.SignaturesAffectedError):
            self._export(certified, manifest)

    def test_a_protected_signed_document_keeps_password_and_signature(self):
        signed = self._export(self._pdf(), self._manifest(self._pdf_last(), options={"encryption": {"user_password": "abrir"}}), self._signature(ANA, field_name="Ana"))
        output = self._export(signed, signature=self._signature(BETO, field_name="Beto"), password="abrir")
        self.assertTrue(self.result["encrypted"])
        self.assertEqual(_statuses(output, "abrir"), {"Ana": (True, True), "Beto": (True, True)})
        with pymupdf.open(output) as document:
            self.assertTrue(document.needs_pass)

    def _pdf_last(self) -> Path:
        return self.root / f"origen-{self.count}.pdf"

    def test_pages_of_another_signed_document_arrive_without_its_signature(self):
        signed, source = self._signed(), self._pdf()
        manifest = self._manifest(source)
        manifest["pages"].append({"id": "importada", "kind": "source", "source_path": str(signed), "source_index": 0})
        self.assertEqual(self.processor.check_signatures(source, manifest)["affected"][0]["signer"], "Ana Peña")
        with self.assertRaises(pdf_signature.SignaturesAffectedError):
            self._export(source, manifest)
        manifest["export_options"] = {"signatures": "remove"}
        self.assertEqual(self.processor.inspect(self._export(source, manifest))["signatures"], [])

    def test_check_tells_what_will_happen_without_changing_anything(self):
        signed = self._signed()
        content = signed.read_bytes()
        untouched = self.processor.check_signatures(signed, self._manifest(signed))
        self.assertEqual((len(untouched["kept"]), untouched["affected"], untouched["can_add_stamp"]), (1, [], True))
        edited = self.processor.check_signatures(signed, self._manifest(signed, [TEXT]))
        self.assertEqual((edited["kept"], len(edited["affected"])), ([], 1))
        self.assertEqual(signed.read_bytes(), content)
        self.assertEqual(len(list(self.root.iterdir())), 2)


class Signing(SignatureCase):
    def _stamp(self, path: Path, name: str) -> tuple[int, pymupdf.Rect]:
        with pymupdf.open(path) as document:
            return next((page.number, widget.rect * page.rotation_matrix) for page in document for widget in page.widgets() if widget.field_name == name)

    def test_unchanged_metadata_keeps_the_signature(self):
        """The interface sends the metadata back exactly as it read it, with its empty entries."""
        signed = self._signed()
        metadata = self.processor.inspect(signed)["metadata"]
        self.assertIn(None, metadata.values())
        manifest = self._manifest(signed)
        manifest["document_operations"] = {"metadata": metadata}
        self.assertEqual(self.processor.check_signatures(signed, manifest)["affected"], [])
        manifest["document_operations"] = {"metadata": {**metadata, "title": "Otro"}}
        self.assertEqual(len(self.processor.check_signatures(signed, manifest)["affected"]), 1)

    def test_the_drawn_signature_becomes_the_stamp(self):
        image = self.root / "trazo.png"
        Image.new("RGB", (120, 40), (0, 0, 255)).save(image)
        signed = self._signed(box={"x": 20, "y": 420, "width": 150, "height": 50})
        drawing = {"id": "trazo", "page_id": "source-1", "type": "signature_visual", "z_index": 9, "rotation": 0,
                   "bounds": {"x": 200, "y": 300, "width": 120, "height": 40}, "style": {}, "payload": {"path": str(image)}}
        manifest = self._manifest(signed, [drawing])
        output = self._export(signed, manifest, self._signature(BETO, field_name="Beto", stamp_object_id="trazo"))
        self.assertEqual(_statuses(output), {"Ana": (True, True), "Beto": (True, True)})
        page, rect = self._stamp(output, "Beto")
        self.assertEqual((page, [round(value) for value in rect]), (1, [200, 300, 320, 340]))
        with pymupdf.open(output) as document:
            self.assertEqual(document[1].get_pixmap().pixel(260, 320), (0, 0, 255))

    def test_position_on_nested_cropped_and_rotated_pages(self):
        import pikepdf

        def nest(path: Path) -> Path:
            nested = self._path("anidado")
            with pikepdf.open(path) as document:
                root, kids = document.Root.Pages, list(document.Root.Pages.Kids)
                groups = []
                for group in (kids[:6], kids[6:]):
                    node = document.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Pages, Kids=pikepdf.Array(group), Count=len(group), Parent=root))
                    for kid in group:
                        kid.Parent = node
                    groups.append(node)
                root.Kids = pikepdf.Array(groups)
                document.save(nested)
            return nested

        page, _ = self._stamp(self._signed(nest(self._pdf(12)), page_index=8), "Ana")
        self.assertEqual(page, 8)

        box = {"x": 20, "y": 200, "width": 180, "height": 54}
        cropped = self._pdf(1, lambda document: document[0].set_cropbox(pymupdf.Rect(50, 100, 350, 450)))
        self.assertEqual([round(value) for value in self._stamp(self._signed(cropped, box=box), "Ana")[1]], [20, 200, 200, 254])

        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                turned = self._pdf(1, lambda document, rotation=rotation: document[0].set_rotation(rotation))
                output = self._signed(turned)
                _, rect = self._stamp(output, "Ana")
                with pymupdf.open(output) as document:
                    page = document[0]
                    self.assertEqual([round(value) for value in rect.normalize()], [36, round(page.rect.height) - 90, 216, round(page.rect.height) - 36])
                    # The words read from left to right on the page as it is shown.
                    words = {word[4]: pymupdf.Rect(word[:4]) * page.rotation_matrix for word in page.get_text("words")}
                first, second = words["Firmado"].normalize(), words["digitalmente"].normalize()
                self.assertLess(first.x1, second.x0 + 1)
                self.assertAlmostEqual(first.y0, second.y0, delta=1)

    def test_crop_made_in_the_same_export(self):
        image = self.root / "trazo.png"
        Image.new("RGB", (120, 40), (0, 0, 255)).save(image)
        source = self._pdf(1)
        drawing = {"id": "trazo", "page_id": "source-0", "type": "signature_visual", "z_index": 9, "bounds": {"x": 200, "y": 300, "width": 120, "height": 40}, "style": {}, "payload": {"path": str(image)}}
        manifest = self._manifest(source, [drawing])
        manifest["pages"][0]["crop"] = {"x": 100, "y": 200, "width": 300, "height": 300}
        output = self._export(source, manifest, self._signature(ANA, field_name="Ana", stamp_object_id="trazo"))
        self.assertEqual([round(value) for value in self._stamp(output, "Ana")[1]], [100, 100, 220, 140])

    def test_an_empty_field_is_signed_in_its_place(self):
        source = self._pdf(prepare=_empty_signature)
        self.assertEqual(self.processor.inspect(source)["signatures"], [{"field_name": "Cliente", "page_index": 0, "signed": False}])
        output = self._signed(source, field_name="Cliente")
        self.assertEqual(_statuses(output), {"Cliente": (True, True)})
        with pymupdf.open(output) as document:
            self.assertIn("Ana Peña", document[0].get_text(clip=(200, 400, 380, 450)))

    def test_certified_documents(self):
        with self.assertRaisesRegex(ValueError, "no admite ningún cambio"):
            self._signed(self._certified(fields.MDPPerm.NO_CHANGES), BETO, field_name="Beto")
        for level in (fields.MDPPerm.FILL_FORMS, fields.MDPPerm.ANNOTATE):
            certified = self._certified(level, self._pdf(prepare=_empty_signature))
            check = self.processor.check_signatures(certified, self._manifest(certified))
            self.assertEqual((check["can_sign"], check["can_add_stamp"]), (True, False))
            with self.assertRaisesRegex(ValueError, "firma visible nueva"):
                self._signed(certified, BETO, field_name="Beto")
            for settings in ({"field_name": "Beto", "visible": False}, {"field_name": "Cliente"}):
                output = self._signed(certified, BETO, **settings)
                self.assertEqual(_statuses(output), {"Ana": (True, True), settings["field_name"]: (True, True)})

    def test_certificate_problems(self):
        source = self._pdf()
        for certificate, message in ((_certificate("Vieja", -60, -30), "caducó"), (_certificate("Futura", 5, 30), "no es válido hasta")):
            output = self._path()
            with self.assertRaisesRegex(ValueError, message):
                self.processor.export(source, output, self._manifest(source), signature=self._signature(certificate))
            self.assertFalse(output.exists())
        with self.assertRaises(ValueError) as raised:
            self._export(source, signature={**self._signature(ANA), "password": "equivocada"})
        self.assertNotIn("equivocada", str(raised.exception))
        self._signed(certificate=_certificate("Cifrado", signs=False))
        self.assertEqual(self.result["signature"]["warnings"], ["key_usage"])
        with self.assertRaisesRegex(ValueError, "Origen de certificado"):
            self._export(source, signature=self._signature(ANA, source="tarjeta"))

    def test_timestamp_changes_the_profile_and_warns_about_plain_http(self):
        self._signed()
        self.assertEqual((self.result["signature"]["profile"], self.result["signature"]["warnings"]), ("PAdES-B-B", []))
        authority = signers.SimpleSigner.load_pkcs12(str(BETO), passphrase=PASSWORD.encode())
        with mock.patch.object(pdf_signature, "_timestamp_client", lambda url: timestamps.DummyTimeStamper(authority.signing_cert, authority.signing_key)):
            for url, warnings in (("https://tsa.invalid", []), ("http://tsa.invalid", ["tsa_unencrypted"])):
                output = self._signed(tsa_url=url)
                self.assertEqual((self.result["signature"]["profile"], self.result["signature"]["warnings"]), ("PAdES-B-T", warnings))
                self.assertTrue(self.processor.inspect(output)["signatures"][0]["timestamped"])
        with self.assertRaisesRegex(ValueError, "https://"):
            self._signed(tsa_url="ftp://tsa.invalid")

    def test_default_names_do_not_collide(self):
        first = self._export(self._pdf(), signature=self._signature(ANA))
        second = self._export(first, signature=self._signature(BETO, visible=False))
        self.assertEqual(list(_statuses(second)), ["EverendSignature", "EverendSignature2"])
        with self.assertRaisesRegex(ValueError, "ya está firmado"):
            self._export(second, signature=self._signature(BETO, field_name="EverendSignature"))


class Reviewing(SignatureCase):
    def test_states_of_a_signature(self):
        signed = self._signed()
        twice = self._signed(signed, BETO, field_name="Beto")
        later = self._path()
        later.write_bytes(signed.read_bytes())
        with pymupdf.open(later) as document:
            document[0].insert_text((50, 90), "DESPUES")
            document.save(later, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        rewritten = self._path()
        with pymupdf.open(signed) as document:
            document.save(rewritten)
        states = lambda path: [item["status"] for item in pdf_signature.inspect_signatures(path)]
        self.assertEqual(states(signed), ["intact"])
        self.assertEqual(states(twice), ["extended", "intact"])
        self.assertEqual(states(later), ["altered"])
        self.assertEqual(states(rewritten), ["broken"])
        review = pdf_signature.inspect_signatures(signed)[0]
        self.assertEqual((review["signer"], review["certification"], review["timestamped"], review["page_index"]), ("Ana Peña", None, False, 0))
        self.assertIsNotNone(datetime.datetime.fromisoformat(review["signed_at"]).tzinfo)
        self.assertEqual(pdf_signature.inspect_signatures(self._certified(fields.MDPPerm.FILL_FORMS))[0]["certification"], "fill_forms")
        self.assertEqual(pdf_signature.inspect_signatures(self._pdf()), [])

    def _run(self, operation: str, files: list[Path], **parameters):
        return OperationService(OutputManager(self.root, create_subfolders=False)).run(OperationRequest(operation, files, parameters, self.root))

    def test_tool_reviews_without_creating_files(self):
        signed = self._signed(self._pdf(prepare=_empty_signature))
        before = sorted(self.root.iterdir())
        result = self._run("review_signatures", [signed, self._pdf()])
        self.assertEqual(result.output_files, [])
        self.assertEqual(len(list(self.root.iterdir())), len(before) + 1)
        first, second = result.metadata["items"]
        self.assertEqual((first["signatures"][0]["signer"], first["signatures"][0]["status"], first["signatures"][0]["page"]), ("Ana Peña", "intact", 1))
        self.assertEqual(first["empty_signature_fields"], [{"name": "Cliente", "page": 1}])
        self.assertIn("no tiene firmas", second["note"])
        self.assertEqual(inspect_for_agent(signed)["signatures"], first["signatures"])

    def test_tools_that_rewrite_remove_and_report(self):
        signed = self._signed()
        cases = [
            ("compress_pdf", {}), ("add_watermark", {"watermark_text": "COPIA"}), ("protect_pdf", {"password": "abrir"}), ("split_pdf", {}), ("merge_pdfs", {}),
            ("edit_pdf", {"edits": [{"action": "replace_text", "find": "Pagina", "replace": "Hoja"}, {"action": "redact", "find": "2"}]}),
        ]
        for operation, parameters in cases:
            with self.subTest(operation=operation):
                result = self._run(operation, [signed, self._pdf()] if operation == "merge_pdfs" else [signed], **parameters)
                self.assertEqual([item["signer"] for item in result.metadata["removed_signatures"]], ["Ana Peña"])
                self.assertIn("Ana Peña", " ".join(result.metadata["warnings"]))
                for output in result.output_files:
                    password = "abrir" if operation == "protect_pdf" else ""
                    self.assertEqual(self.processor.inspect(output, password)["signatures"], [])
                    self.assertNotIn(b"ByteRange", output.read_bytes())
                    with pymupdf.open(output) as document:
                        document.authenticate(password)
                        self.assertNotIn("Firmado", "".join(page.get_text() for page in document))
        self.assertEqual(_statuses(signed), {"Ana": (True, True)})

    def test_recognizing_text_removes_the_signature(self):
        from test_pdf_tools import FakeSession

        output = self.root / "ocr.pdf"
        PDFTools.ocr_pdf(self._signed(), output, all_pages=True, session_factory=FakeSession)
        self.assertEqual(self.processor.inspect(output)["signatures"], [])
        self.assertNotIn(b"ByteRange", output.read_bytes())

    def test_the_app_can_ask_through_the_bridge(self):
        from src.bridge.cli import BridgeServer

        signed = self._signed()
        manifest = self._manifest(signed, options={"flatten_forms": True, "flatten_annotations": True})
        server, answers = BridgeServer(), []
        server.emit = answers.append
        server.handle({"id": "1", "command": "check_pdf_signatures", "input_file": str(signed), "manifest": self._manifest(signed)})
        server.handle({"id": "2", "command": "check_pdf_signatures", "input_file": str(signed), "manifest": manifest})
        server.handle({"id": "3", "command": "check_pdf_signatures", "input_file": str(self.root / "no-existe.pdf"), "manifest": {}})
        self.assertEqual([len(answer["signature_check"]["kept"]) for answer in answers[:2]], [1, 0])
        self.assertEqual(answers[1]["signature_check"]["affected"][0]["signer"], "Ana Peña")
        self.assertFalse(answers[2]["ok"])

    def test_unlocking_reports_the_signature_it_removes(self):
        source = self._pdf()
        signed = self._export(source, self._manifest(source, options={"encryption": {"user_password": "abrir"}}), self._signature(ANA))
        result = self._run("unlock_pdf", [signed], password="abrir")
        self.assertEqual(result.metadata["removed_signatures"][0]["signer"], "Ana Peña")
        self.assertEqual(self.processor.inspect(result.output_files[0])["signatures"], [])

    def test_unsigned_documents_get_no_warning(self):
        result = self._run("add_watermark", [self._pdf()], watermark_text="COPIA")
        self.assertNotIn("removed_signatures", result.metadata)

    def test_an_agent_prepares_the_field_and_a_person_signs_it(self):
        result = self._run("edit_pdf", [self._pdf()], edits=[{"action": "add_signature_field", "page": 2, "x": 100, "y": 300, "width": 180, "height": 60, "name": "firma_cliente"}])
        prepared = result.output_files[0]
        self.assertEqual(inspect_for_agent(prepared)["empty_signature_fields"], [{"name": "firma_cliente", "page": 2}])
        self.assertEqual(_statuses(self._signed(prepared, field_name="firma_cliente")), {"firma_cliente": (True, True)})

    def test_no_agent_tool_can_sign(self):
        from src.mcp.server import all_mcp_tools

        for tool in all_mcp_tools():
            self.assertFalse({"certificate", "certificate_path", "signature", "tsa_url"} & set(tool["input_schema"]["properties"]), tool["name"])


if __name__ == "__main__":
    unittest.main()
