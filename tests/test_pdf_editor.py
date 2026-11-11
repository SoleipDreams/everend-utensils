"""Integration tests for the non-destructive PDF editor pipeline."""

from __future__ import annotations

import datetime
import tempfile
import unittest
from pathlib import Path

import pymupdf
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from reportlab.pdfgen import canvas

from src.processors.pdf_editor_processor import PDFEditorProcessor


class PDFEditorProcessorTests(unittest.TestCase):
    def test_export_save_options_follow_compression_choice(self):
        self.assertEqual(
            PDFEditorProcessor._export_save_options({"optimize": True}),
            {"garbage": 4, "deflate": True, "clean": False},
        )
        self.assertEqual(
            PDFEditorProcessor._export_save_options({"optimize": False}),
            {"garbage": 0, "deflate": False, "clean": False},
        )

    def _source(self, root: Path) -> Path:
        source = root / "source.pdf"
        document = canvas.Canvas(str(source))
        document.drawString(72, 720, "Secret first page")
        document.showPage()
        document.drawString(72, 720, "Public second page")
        document.save()
        return source

    @staticmethod
    def _manifest(source: Path, inspection: dict, pages: list[dict] | None = None, objects: list[dict] | None = None) -> dict:
        return {
            "schema_version": 1,
            "source": {"path": str(source), "fingerprint": inspection["fingerprint"]},
            "pages": pages or [
                {
                    "id": page["id"],
                    "kind": "source",
                    "source_index": page["source_index"],
                    "source_path": str(source),
                    "width": page["width"],
                    "height": page["height"],
                    "rotation": page["rotation"],
                }
                for page in inspection["pages"]
            ],
            "objects": objects or [],
            "document_operations": {},
            "export_options": {"optimize": True, "flatten_forms": False, "flatten_annotations": False},
        }

    def test_inspect_and_export_reordered_pages(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-") as directory:
            root = Path(directory)
            source = self._source(root)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            self.assertEqual(inspection["page_count"], 2)
            self.assertIn("Helvetica", inspection["fonts"])
            self.assertEqual(inspection["image_count"], 0)
            self.assertGreaterEqual(inspection["text_block_count"], 2)
            pages = []
            for source_index in (1, 0):
                page = inspection["pages"][source_index]
                pages.append({**page, "kind": "source", "source_path": str(source)})
            output = root / "reordered.pdf"

            result = processor.export(source, output, self._manifest(source, inspection, pages=pages))

            self.assertEqual(result["page_count"], 2)
            with pymupdf.open(output) as document:
                self.assertIn("Public second page", document[0].get_text())
                self.assertIn("Secret first page", document[1].get_text())

    def test_replacement_physically_removes_original_text_and_adds_form(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-redaction-") as directory:
            root = Path(directory)
            source = self._source(root)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            block = inspection["pages"][0]["text_blocks"][0]
            replacement_bounds = {**block["bounds"], "width": 220, "height": 28}
            objects = [
                {
                    "id": "replacement",
                    "page_id": "source-0",
                    "type": "edit_text",
                    "bounds": replacement_bounds,
                    "rotation": 0,
                    "z_index": 1,
                    "style": {"font_size": 12, "font_name": "helv", "color": "#172033", "fill": "#ffffff"},
                    "payload": {"text": "Public replacement"},
                },
                {
                    "id": "field",
                    "page_id": "source-0",
                    "type": "form_field",
                    "bounds": {"x": 72, "y": 120, "width": 180, "height": 28},
                    "rotation": 0,
                    "z_index": 2,
                    "style": {},
                    "payload": {"field_type": "text", "name": "customer_name", "value": "Ada", "required": True, "help": "Customer name"},
                },
            ]
            output = root / "edited.pdf"

            processor.export(source, output, self._manifest(source, inspection, objects=objects))

            with pymupdf.open(output) as document:
                extracted = document[0].get_text()
                self.assertNotIn("Secret first page", extracted)
                self.assertIn("Public replacement", extracted)
                widgets = list(document[0].widgets() or [])
                self.assertEqual(widgets[0].field_name, "customer_name")
                self.assertEqual(widgets[0].field_value, "Ada")
                self.assertTrue(widgets[0].field_flags & pymupdf.PDF_FIELD_IS_REQUIRED)
                self.assertEqual(widgets[0].field_label, "Customer name")

    def test_edit_uses_original_bounds_and_keeps_nearby_text(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-precise-") as directory:
            root = Path(directory)
            source = root / "source.pdf"
            pdf = canvas.Canvas(str(source))
            pdf.drawString(72, 720, "Original")
            pdf.drawString(180, 720, "Neighbor")
            pdf.save()
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            blocks = inspection["pages"][0]["text_blocks"]
            block = next(item for item in blocks if "Original" in item["text"])
            item = {
                "id": "precise", "page_id": "source-0", "type": "edit_text",
                "bounds": {"x": 72, "y": 150, "width": 180, "height": 30},
                "style": {"font_size": 12, "font_name": "helv"},
                "payload": {"text": "Changed", "original_text": block["text"], "original_bounds": [block["bounds"]]},
            }
            output = root / "edited.pdf"
            processor.export(source, output, self._manifest(source, inspection, objects=[item]))
            with pymupdf.open(output) as document:
                text = document[0].get_text()
                self.assertNotIn("Original", text)
                self.assertIn("Neighbor", text)
                self.assertIn("Changed", text)

    def test_replacement_preserves_original_font_size_and_baseline(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-metrics-") as directory:
            root = Path(directory)
            source = self._source(root)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            block = inspection["pages"][0]["text_blocks"][0]
            item = {"id": "metrics", "page_id": "source-0", "type": "edit_text", "bounds": block["bounds"],
                    "style": {"font_size": block["size"], "font_name": "helv"},
                    "payload": {"text": "Replacement text", "original_text": block["text"],
                                "original_bounds": [block["bounds"]], "original_origin": block["origin"]}}
            output = root / "metrics.pdf"
            processor.export(source, output, self._manifest(source, inspection, objects=[item]))
            with pymupdf.open(output) as document:
                span = document[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
                self.assertEqual(span["text"], "Replacement text")
                self.assertAlmostEqual(span["size"], block["size"], places=1)
                self.assertAlmostEqual(span["origin"][1], block["origin"][1], places=1)

    def test_selecting_unchanged_text_preserves_original(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-unchanged-") as directory:
            root = Path(directory)
            source = self._source(root)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            block = inspection["pages"][0]["text_blocks"][0]
            item = {"id": "unchanged", "page_id": "source-0", "type": "edit_text", "bounds": block["bounds"],
                    "style": {}, "payload": {"text": block["text"], "original_text": block["text"], "original_bounds": [block["bounds"]]}}
            output = root / "unchanged.pdf"
            processor.export(source, output, self._manifest(source, inspection, objects=[item]))
            with pymupdf.open(output) as document:
                self.assertIn("Secret first page", document[0].get_text())

    def test_original_is_never_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-original-") as directory:
            root = Path(directory)
            source = self._source(root)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            with self.assertRaisesRegex(ValueError, "no sobrescribe"):
                processor.export(source, source, self._manifest(source, inspection))

    def test_encrypted_pdf_requires_session_password(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-encrypted-") as directory:
            root = Path(directory)
            source = self._source(root)
            encrypted = root / "encrypted.pdf"
            with pymupdf.open(source) as document:
                document.save(
                    encrypted,
                    encryption=pymupdf.PDF_ENCRYPT_AES_256,
                    owner_pw="owner-secret",
                    user_pw="session-secret",
                )

            processor = PDFEditorProcessor()
            with self.assertRaises(PermissionError):
                processor.inspect(encrypted, "incorrect")
            inspection = processor.inspect(encrypted, "session-secret")

            self.assertTrue(inspection["encrypted"])
            self.assertEqual(inspection["page_count"], 2)

    def test_document_operations_are_materialized(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-document-") as directory:
            root = Path(directory)
            source = self._source(root)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            manifest = self._manifest(source, inspection)
            manifest["document_operations"] = {
                "watermark": "DRAFT",
                "header": "Everend",
                "footer": "Local PDF editor",
                "page_numbers": True,
                "metadata": {"title": "Edited document"},
            }
            manifest["objects"] = [{
                "id": "redaction-regression",
                "page_id": "source-0",
                "type": "edit_text",
                "bounds": {"x": 70, "y": 55, "width": 230, "height": 28},
                "rotation": 0,
                "z_index": 1,
                "style": {"font_size": 12, "fill": "#ffffff", "color": "#172033"},
                "payload": {"text": "Replacement remains visible"},
            }]
            output = root / "document-operations.pdf"

            processor.export(source, output, manifest)

            with pymupdf.open(output) as document:
                text = document[0].get_text()
                self.assertIn("DRAFT", text)
                self.assertIn("Everend", text)
                self.assertIn("1 / 2", text)
                self.assertEqual(document.metadata["title"], "Edited document")
                center = document[0].get_pixmap(
                    clip=pymupdf.Rect(180, 350, 430, 450),
                    colorspace=pymupdf.csRGB,
                    alpha=False,
                )
                self.assertLess(min(center.samples), 245)

    def test_rotated_pages_keep_unrotated_manifest_coordinates(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-rotation-") as directory:
            root = Path(directory)
            source = self._source(root)
            rotated = root / "rotated.pdf"
            with pymupdf.open(source) as document:
                document[0].set_rotation(90)
                document.save(rotated)
            processor = PDFEditorProcessor()
            inspection = processor.inspect(rotated)
            page = inspection["pages"][0]
            self.assertEqual(page["rotation"], 90)
            self.assertAlmostEqual(page["width"], 595.28, places=1)
            self.assertAlmostEqual(page["height"], 841.89, places=1)
            manifest = self._manifest(rotated, inspection)
            manifest["objects"] = [{
                "id": "rotated-text",
                "page_id": "source-0",
                "type": "text",
                "bounds": {"x": 72, "y": 120, "width": 220, "height": 30},
                "rotation": 0,
                "z_index": 1,
                "style": {"font_size": 12, "color": "#172033"},
                "payload": {"text": "Unrotated coordinate space"},
            }]
            output = root / "rotated-edited.pdf"

            processor.export(rotated, output, manifest)

            with pymupdf.open(output) as document:
                self.assertEqual(document[0].rotation, 90)
                self.assertIn("Unrotated coordinate space", document[0].get_text())

    def test_pades_signature_is_embedded(self):
        with tempfile.TemporaryDirectory(prefix="everend-editor-signature-") as directory:
            root = Path(directory)
            source = self._source(root)
            certificate_path = root / "test.p12"
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Everend Test")])
            now = datetime.datetime.now(datetime.timezone.utc)
            certificate = (
                x509.CertificateBuilder()
                .subject_name(name)
                .issuer_name(name)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .sign(key, hashes.SHA256())
            )
            certificate_path.write_bytes(
                pkcs12.serialize_key_and_certificates(
                    b"everend-test",
                    key,
                    certificate,
                    None,
                    serialization.BestAvailableEncryption(b"secret"),
                )
            )
            processor = PDFEditorProcessor()
            inspection = processor.inspect(source)
            output = root / "signed.pdf"

            result = processor.export(
                source,
                output,
                self._manifest(source, inspection),
                signature={
                    "enabled": True,
                    "certificate_path": str(certificate_path),
                    "password": "secret",
                    "visible": True,
                    "page_index": 0,
                },
            )

            self.assertTrue(result["signed"])
            self.assertEqual(result["signature"]["validation"], "cryptographically-valid")
            from pyhanko.pdf_utils.reader import PdfFileReader

            with output.open("rb") as signed:
                self.assertEqual(len(PdfFileReader(signed).embedded_signatures), 1)
            self.assertTrue(processor.inspect(output)["signatures"][0]["signed"])

            second_signature = root / "signed-twice.pdf"
            signed_inspection = processor.inspect(output)
            second_result = processor.export(
                output,
                second_signature,
                self._manifest(output, signed_inspection),
                signature={
                    "enabled": True,
                    "certificate_path": str(certificate_path),
                    "password": "secret",
                    "visible": False,
                    "field_name": "EverendSignature2",
                },
            )
            self.assertTrue(second_result["signature"]["incremental"])
            with second_signature.open("rb") as signed:
                self.assertEqual(len(PdfFileReader(signed).embedded_signatures), 2)

            wrong_password_output = root / "wrong-password.pdf"
            with self.assertRaises(Exception):
                processor.export(
                    source,
                    wrong_password_output,
                    self._manifest(source, inspection),
                    signature={
                        "enabled": True,
                        "certificate_path": str(certificate_path),
                        "password": "incorrect",
                    },
                )
            self.assertFalse(wrong_password_output.exists())

            tsa_failure_output = root / "tsa-failure.pdf"
            with self.assertRaises(Exception):
                processor.export(
                    source,
                    tsa_failure_output,
                    self._manifest(source, inspection),
                    signature={
                        "enabled": True,
                        "certificate_path": str(certificate_path),
                        "password": "secret",
                        "tsa_url": "http://127.0.0.1:1",
                    },
                )
            self.assertFalse(tsa_failure_output.exists())


if __name__ == "__main__":
    unittest.main()
