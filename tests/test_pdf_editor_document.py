"""Passwords, bookmarks and existing annotations in the PDF editor export."""

from __future__ import annotations

import datetime
import tempfile
import unittest
from pathlib import Path

import pymupdf

from src.processors.pdf_editor_processor import PDFEditorProcessor


class EditorDocumentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="everend-editor-document-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.pdf"

    def _save(self, pages: int = 1, draw=None, toc=None, **options) -> None:
        with pymupdf.open() as document:
            for index in range(pages):
                document.new_page(width=400, height=500).insert_text((50, 50), f"Pagina {index + 1}")
            if draw:
                draw(document[0])
            if toc:
                document.set_toc(toc)
            document.save(self.source, **options)

    def _export(self, objects=(), operations=None, options=None, order=None, password="", signature=None, rotation=None):
        processor = PDFEditorProcessor()
        inspection = processor.inspect(self.source, password)
        pages = [{**page, "kind": "source"} for page in inspection["pages"]]
        if rotation is not None:
            pages[0]["rotation"] = rotation
        manifest = {
            "schema_version": 1, "source": {"path": str(self.source), "fingerprint": inspection["fingerprint"]},
            "pages": [pages[index] for index in order] if order else pages, "objects": list(objects),
            "document_operations": operations or {}, "export_options": options or {},
        }
        self.count = getattr(self, "count", 0) + 1
        self.output = self.root / f"output-{self.count}.pdf"
        self.result = processor.export(self.source, self.output, manifest, password=password, signature=signature)
        document = pymupdf.open(self.output)
        self.addCleanup(lambda: document.is_closed or document.close())
        return document

    def _annotations(self) -> dict[str, dict]:
        return {item["type"]: item for item in PDFEditorProcessor().inspect(self.source)["pages"][0]["annotations"]}

    @staticmethod
    def _edit(annotation: dict, **payload) -> dict:
        return {"id": f"annotation-{annotation['xref']}", "page_id": "source-0", "type": "edit_annotation", "z_index": 1,
                "bounds": annotation["bounds"], "style": {}, "payload": {"xref": annotation["xref"], **payload}}

    # Passwords

    def test_password_and_permissions(self):
        self._save()
        document = self._export(options={"encryption": {"user_password": "clave ñ", "allow_print": True, "allow_copy": False, "allow_modify": False}})
        self.assertTrue(document.needs_pass)
        self.assertFalse(document.authenticate("otra"))
        self.assertEqual(document.authenticate("clave ñ"), 2)  # Opened as a user, not as the owner.
        self.assertIn("256-bit AES", document.metadata["encryption"])
        self.assertTrue(document.permissions & pymupdf.PDF_PERM_PRINT)
        for denied in (pymupdf.PDF_PERM_COPY, pymupdf.PDF_PERM_MODIFY, pymupdf.PDF_PERM_ANNOTATE, pymupdf.PDF_PERM_ASSEMBLE):
            self.assertFalse(document.permissions & denied)
        self.assertIn("Pagina 1", document[0].get_text())
        self.assertTrue(self.result["encrypted"])
        self.assertNotIn("clave", str(self.result))

    def test_owner_password_is_used_and_must_differ(self):
        self._save()
        document = self._export(options={"encryption": {"user_password": "abrir", "owner_password": "duenio"}})
        self.assertEqual(document.authenticate("duenio"), 4)
        for settings in ({"user_password": ""}, {"user_password": "igual-1", "owner_password": "igual-1"}, {"user_password": "x" * 128}):
            with self.assertRaises(ValueError) as failure:
                self._export(options={"encryption": settings})
            self.assertNotIn("igual-1", str(failure.exception))
        with self.assertRaisesRegex(ValueError, "archivos adicionales"):
            self._export(options={"encryption": {"user_password": "abrir"}, "post_actions": ["text"]})

    def test_copy_of_a_protected_pdf_has_no_password_unless_requested(self):
        self._save(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="vieja", owner_pw="d")
        self.assertTrue(PDFEditorProcessor().inspect(self.source, "vieja")["encrypted"])
        self.assertFalse(self._export(password="vieja").needs_pass)
        self.assertFalse(self.result["encrypted"])
        protected = self._export(password="vieja", options={"encryption": {"user_password": "nueva"}})
        self.assertFalse(protected.authenticate("vieja"))
        self.assertTrue(protected.authenticate("nueva"))

    def test_signature_and_password_work_together(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography.x509.oid import NameOID
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Everend Test")])
        now = datetime.datetime.now(datetime.timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                       .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                       .not_valid_after(now + datetime.timedelta(days=30)).sign(key, hashes.SHA256()))
        store = self.root / "test.p12"
        store.write_bytes(pkcs12.serialize_key_and_certificates(b"t", key, certificate, None, serialization.BestAvailableEncryption(b"secret")))
        signature = {"enabled": True, "certificate_path": str(store), "password": "secret", "visible": True}

        self._save()
        document = self._export(options={"encryption": {"user_password": "abrir", "allow_modify": False}}, signature=signature)
        self.assertTrue(self.result["signed"] and self.result["encrypted"])
        self.assertEqual(document.authenticate("abrir"), 2)
        self.assertIn("256-bit AES", document.metadata["encryption"])
        self.assertFalse(document.permissions & pymupdf.PDF_PERM_MODIFY)
        self.assertTrue(document.permissions & pymupdf.PDF_PERM_COPY)
        self.assertIn("Pagina 1", document[0].get_text())
        with self.output.open("rb") as signed:
            reader = PdfFileReader(signed)
            reader.decrypt("abrir")
            embedded = reader.embedded_signatures[0]
            # With its own context, so that the certificates of the system are not opened.
            status = validate_pdf_signature(embedded, ValidationContext(trust_roots=[embedded.signer_cert], allow_fetching=False))
            self.assertTrue(status.intact and status.valid)

        # A protected source has to be rewritten before it can be signed.
        self._save(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="vieja", owner_pw="d")
        self.assertFalse(self._export(password="vieja", signature=signature).needs_pass)
        self.assertTrue(self.result["signed"])

    # Bookmarks

    def test_bookmarks_follow_their_page(self):
        self._save(pages=3, toc=[[1, "Uno", 1], [2, "Dos", 2], [1, "Tres", 3]])
        self.assertEqual(PDFEditorProcessor().inspect(self.source)["table_of_contents"], [[1, "Uno", 1], [2, "Dos", 2], [1, "Tres", 3]])
        bookmarks = [{"title": "Final", "page_id": "source-2", "level": 1}, {"title": "Detalle ñ", "page_id": "source-0", "level": 3}, {"title": "Fuera", "page_id": "source-1", "level": 1}]
        document = self._export(operations={"bookmarks": bookmarks}, order=[2, 0])
        self.assertEqual(document.get_toc(), [[1, "Final", 1], [2, "Detalle ñ", 2]])
        self.assertEqual(self._export(operations={"bookmarks": []}).get_toc(), [])

    def test_original_bookmarks_stay_without_the_parent_page(self):
        self._save(pages=3, toc=[[1, "Uno", 1], [2, "Dos", 2], [3, "Tres", 3]])
        self.assertEqual(self._export().get_toc(), [[1, "Uno", 1], [2, "Dos", 2], [3, "Tres", 3]])
        self.assertEqual(self._export(order=[1, 2]).get_toc(), [[1, "Dos", 1], [2, "Tres", 2]])

    # Existing annotations

    @staticmethod
    def _annotate(page: pymupdf.Page) -> None:
        page.add_highlight_annot(pymupdf.Rect(50, 40, 100, 52))
        note = page.add_text_annot((300, 20), "Nota original")
        page.parent.xref_set_key(note.xref, "IRT", f"{next(page.annots()).xref} 0 R")
        page.add_freetext_annot(pymupdf.Rect(20, 100, 160, 140), "Texto libre", fontsize=11, text_color=(1, 0, 0), fill_color=(1, 1, 0.8))
        page.add_rect_annot(pymupdf.Rect(200, 200, 250, 240))
        page.add_ink_annot([[(10, 200), (50, 220), (60, 200)]])
        page.add_stamp_annot(pymupdf.Rect(20, 300, 100, 340))

    def test_inspection_describes_annotations(self):
        self._save(draw=self._annotate)
        found = self._annotations()
        self.assertEqual(set(found), {"Highlight", "Text", "FreeText", "Square", "Ink", "Stamp"})
        self.assertEqual(found["Highlight"]["rects"], [{"x": 50, "y": 40, "width": 50, "height": 12}])
        self.assertEqual(found["Text"]["text"], "Nota original")
        self.assertEqual((found["FreeText"]["color"], found["FreeText"]["fill"], found["FreeText"]["font_size"]), ("#ff0000", "#ffffcc", 11))
        self.assertEqual(found["Ink"]["strokes"], [[[10, 200], [50, 220], [60, 200]]])
        self.assertFalse(found["Stamp"]["can_edit_color"])

    def test_annotations_change_text_and_color_and_the_rest_stay(self):
        self._save(draw=self._annotate)
        found = self._annotations()
        for rotation in (None, 90):
            document = self._export([
                self._edit(found["Text"], text="Nota nueva"),
                self._edit(found["FreeText"], text="Cambiado", color="#0000ff"),
                self._edit(found["Square"], color="#00ff00"),
                self._edit(found["Highlight"]),
            ], rotation=rotation)
            page = document[0]  # Annotations are only valid while their page is alive.
            result = {annot.type[1]: annot.xref for annot in page.annots()}
            self.assertEqual(set(result), set(found))
            info = lambda kind: page.load_annot(result[kind])
            self.assertEqual(info("Text").info["content"], "Nota nueva")
            self.assertEqual(info("FreeText").info["content"], "Cambiado")
            self.assertIn("0 0 1 rg", document.xref_get_key(result["FreeText"], "DA")[1])
            self.assertIn("Cambiado", info("FreeText").get_text())
            self.assertEqual(info("Square").colors["stroke"], [0, 1, 0])
            self.assertEqual(info("Highlight").colors["stroke"], [1, 1, 0])
            # A reply still belongs to the annotation it answers.
            self.assertEqual(document.xref_get_key(result["Text"], "IRT"), ("xref", f"{result['Highlight']} 0 R"))

    def test_annotations_are_deleted(self):
        self._save(draw=self._annotate)
        found = self._annotations()
        document = self._export([self._edit(found["Square"], action="delete"), self._edit(found["FreeText"], action="delete")])
        self.assertEqual({annot.type[1] for annot in document[0].annots()}, {"Highlight", "Text", "Ink", "Stamp"})
        document = self._export([self._edit(found["Highlight"], action="delete"), self._edit(found["Text"], action="delete")])
        self.assertEqual({annot.type[1] for annot in document[0].annots()}, {"FreeText", "Square", "Ink", "Stamp"})

    def test_invalid_annotation_edits_are_rejected(self):
        self._save(draw=self._annotate)
        found = self._annotations()
        with self.assertRaisesRegex(ValueError, "color"):
            self._export([self._edit(found["Stamp"], color="#00ff00")])
        with self.assertRaisesRegex(ValueError, "No se encontró"):
            self._export([self._edit({**found["Stamp"], "xref": 9999}, action="delete")])


if __name__ == "__main__":
    unittest.main()
