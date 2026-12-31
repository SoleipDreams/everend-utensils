"""Ocultar datos personales: qué se encuentra, qué se propone y que nada confirmado quede en la copia. Todos los datos son inventados."""

import asyncio
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fitz
from PIL import Image, ImageDraw, ImageFont

from src.agent_cli import main as cli
from src.core.job_queue import JobManager, JobStore
from src.core.models import OperationRequest
from src.core.operation_service import OperationService
from src.core.plans import plan_operation
from src.mcp.server import create_server
from src.processors import pdf_privacy, personal_data
from src.processors.ocr_engine import OcrUnavailable, OcrWord
from src.processors.personal_data import SearchableText, cover, custom_value, detect, mask, valid_ruc
from src.utils.file_manager import OutputManager

TOOL = "redact_personal_data"
RUC = next("2055512345" + str(digit) for digit in range(10) if valid_ruc("2055512345" + str(digit)))


def found(text):
    return [(match.category, text[match.start:match.end], match.sure) for match in detect(text)]


class DetectionTests(unittest.TestCase):
    def check(self, text, *expected):
        self.assertEqual(found(text), list(expected), text)

    def test_peruvian_identity_numbers_need_context(self):
        self.check("identificado con DNI N° 12345678 y", ("dni", "12345678", True))
        self.check("D.N.I. 12345678 y 87654321", ("dni", "12345678", True), ("dni", "87654321", True))
        self.check("DNI: 1234\n5678", ("dni", "1234\n5678", True))
        self.check("12345678 (DNI)", ("dni", "12345678", True))
        self.check("Cliente: Rosa Quispe 45678912", ("dni", "45678912", False))
        for text in ("Factura 12345678", "20240115", "Expediente 12345678 del cliente", "total S/ 12345678.00", "Código: 12345678"):
            self.check(text)

    def test_ruc_uses_its_check_digit(self):
        self.check(f"empresa {RUC}", ("ruc", RUC, True))
        wrong = RUC[:-1] + str((int(RUC[-1]) + 1) % 10)
        self.check(f"empresa {wrong}")
        self.check(f"RUC {wrong}", ("ruc", wrong, False))

    def test_other_identity_numbers(self):
        self.check("12345678Z", ("other_id", "12345678Z", True))
        self.check("12345678A")
        self.check("NIE X1234567L", ("other_id", "X1234567L", True))
        self.check("529.982.247-25", ("other_id", "529.982.247-25", True))
        self.check("529.982.247-26")
        self.check("HEGG560427MVZRRL04", ("other_id", "HEGG560427MVZRRL04", True))
        self.check("Pasaporte N° AB123456", ("other_id", "AB123456", True))
        self.check("modelo AB123456")

    def test_contact_data(self):
        self.check("a ana.ruiz@example.com.pe.", ("email", "ana.ruiz@example.com.pe", True))
        self.check("ana@\nexample.org", ("email", "ana@\nexample.org", True))
        self.check("Tel. 01 234 5678", ("phone", "01 234 5678", True))
        self.check("+51 987 654 321", ("phone", "+51 987 654 321", True))
        self.check("+34 612 34 56 78", ("phone", "+34 612 34 56 78", True))
        self.check("987 654 321", ("phone", "987 654 321", False))
        self.check("Dirección: Jr. Las Flores 456, Miraflores", ("address", "Jr. Las Flores 456, Miraflores", True))
        for text in ("Dirección General de Aduanas 2020", "La dirección aprobó 12 proyectos", "987654321.50"):
            self.check(text)

    def test_bank_data(self):
        self.check("4111 1111 1111 1111", ("card", "4111 1111 1111 1111", True))
        self.check("4111 1111 1111 1112")
        self.check("ES91 2100 0418 4502 0005 1332 a nombre", ("bank_account", "ES91 2100 0418 4502 0005 1332", True))
        self.check("ES92 2100 0418 4502 0005 1332")
        self.check("CCI: 00219300123456789012", ("bank_account", "00219300123456789012", True))
        self.check("Cuenta de ahorros 193-1234567-0-89", ("bank_account", "193-1234567-0-89", True))

    def test_dates_only_when_they_are_of_birth(self):
        self.check("Fecha de nacimiento: 12/03/1985", ("birth_date", "12/03/1985", True))
        self.check("born on March 12, 1985", ("birth_date", "March 12, 1985", True))
        self.check("Fecha: 12/03/1985")

    def test_the_same_value_written_in_another_way(self):
        text = SearchableText("Señor JUAN  PÉREZ, Pérez-\nez y perezoso; +51 987-654 321, 9876543210, x.ana@a.com ana@a.com.pe ana@a.com")
        for word, expected in (("juan perez", ["JUAN  PÉREZ"]), ("perezez", ["Pérez-\nez"]), ("987654321", ["987-654 321"]), ("ana@a.com", ["ana@a.com"])):
            self.assertEqual([text.text[start:end] for start, end in text.find(custom_value(word))], expected)
        self.assertIsNone(custom_value(" a "))
        self.assertEqual(cover("Ficha de Juan Pérez", [custom_value("juan perez")]), "Ficha de •••")

    def test_masks_do_not_reveal_the_value(self):
        self.assertEqual(mask("dni", "12345678"), "••••••78")
        self.assertEqual(mask("email", "ana.ruiz@example.com"), "a•••@•••.com")
        self.assertEqual(mask("custom", "Ana Ruiz"), "•••")


def write(page, x, y, text, **options):
    page.insert_text((x, y), text, fontsize=options.pop("fontsize", 11), **options)


def person(path: Path) -> Path:
    """Two pages with the same person in the text, the properties, a bookmark, a field, a note and a link."""
    document = fitz.open()
    page = document.new_page()
    write(page, 72, 72, "Contrato entre las partes")
    write(page, 72, 86, "DNI: 12345678, vecino de la zona")
    write(page, 72, 100, "Linea vecina que debe quedarse")
    write(page, 72, 150, "Correo: ana.ruiz@example.com")
    write(page, 72, 200, "Escribir aqui")
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(70, 188, 150, 204), "uri": "mailto:ana.ruiz@example.com"})
    write(page, 72, 250, "Telefono:")
    widget = fitz.Widget()
    widget.rect, widget.field_name, widget.field_type, widget.field_value = fitz.Rect(140, 238, 260, 256), "campo1", fitz.PDF_WIDGET_TYPE_TEXT, "987654321"
    page.add_widget(widget)
    page.add_text_annot((400, 72), "Llamar a ana.ruiz@example.com")
    second = document.new_page()
    write(second, 72, 72, "Pedido 55555555 y otra mencion: 12345678")
    document.set_metadata({"title": "Ficha 12345678", "author": "Oficina"})
    document.set_toc([[1, "Caso 12345678", 1], [1, "Anexo", 2]])
    document.save(path)
    document.close()
    return path


def words_of(lines):
    result = []
    for number, (x, y, text, size) in enumerate(lines, start=1):
        for word in text.split():
            result.append(OcrWord(word, x, y, len(word) * size * 0.55, size, number))
            x += (len(word) + 1) * size * 0.55
    return result


class FakeOcr:
    """Reads what was drawn on a scan, except where the picture is black."""

    lines: list = []
    max_dimension = 10000

    def __init__(self, _language):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def close(self):
        pass

    def recognize(self, image):
        with Image.open(image) as opened:
            picture = opened.convert("L")
            read = []
            for word in words_of(self.lines):
                box = (int(word.x), int(word.y), int(word.x + word.width), int(word.y + word.height))
                if picture.crop(box).resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)) > 60:
                    read.append(word)
        return read


def self_signed(name):
    """A signer made for the test and never written to disk."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    from pyhanko.sign import signers

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject, now = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]), datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2))
        .add_extension(x509.KeyUsage(True, True, False, False, False, False, False, False, False), True).sign(key, hashes.SHA256())
    )
    return signers.SimpleSigner.load_pkcs12_data(pkcs12.serialize_key_and_certificates(b"t", key, certificate, None, serialization.NoEncryption()), other_certs=[])


class PrivacyCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.addCleanup(pdf_privacy._ocr_cache.clear)

    def plan(self, *files, **params):
        return plan_operation(TOOL, list(files), params)["files"]

    def run_tool(self, *files, **params):
        service = OperationService(OutputManager(self.root / "salida", create_subfolders=False))
        return service.run(OperationRequest(TOOL, list(files), params, self.root / "salida"))

    def everything(self, path):
        """All the text that can be taken out of a file, including the inside of its objects."""
        parts = []
        with fitz.open(path) as document:
            parts += [str(value) for value in document.metadata.values()] + [str(document.get_toc())]
            for page in document:
                parts.append(page.get_text(clip=fitz.INFINITE_RECT()))
                parts += [str(widget.field_value) for widget in page.widgets() or []]
                parts += [str(annot.info) for annot in page.annots() or []]
                parts += [str(link) for link in page.get_links()]
            for xref in range(1, document.xref_length()):
                parts.append(document.xref_object(xref))
                if document.xref_is_stream(xref):
                    parts.append((document.xref_stream(xref) or b"").decode("latin-1"))
        return "\n".join(parts)


class RedactionTests(PrivacyCase):
    def test_the_proposal_covers_every_place_and_creates_nothing(self):
        source = person(self.root / "ficha.pdf")
        entry = self.plan(source)[0]
        places = sorted((item["category"], item["page"] or 0, item["place"], item["confidence"]) for item in entry["findings"])
        self.assertEqual(places, [
            ("dni", 0, "document", "sure"), ("dni", 0, "document", "sure"), ("dni", 1, "text", "sure"), ("dni", 2, "text", "sure"),
            ("email", 1, "link", "sure"), ("email", 1, "note", "sure"), ("email", 1, "text", "sure"), ("phone", 1, "field", "sure"),
        ])
        self.assertEqual(len({item["group"] for item in entry["findings"]}), 3)
        self.assertNotIn("12345678", "".join(item["id"] for item in entry["findings"]))
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["ficha.pdf"])
        first = next(item for item in entry["findings"] if item["page"] == 1 and item["category"] == "dni")
        self.assertTrue(first["before"].endswith("DNI: "))
        x, y, width, height = first["areas"][0]
        self.assertTrue(72 < x * 595 < 110 and 74 < y * 842 < 90 and width * 595 < 60)

    def test_one_confirmation_removes_the_value_from_the_whole_file(self):
        source = person(self.root / "ficha 12345678.pdf")
        original = source.read_bytes()
        ids = [item["id"] for item in self.plan(source)[0]["findings"] if item["page"] == 1 and item["place"] in {"text", "field"}]
        result = self.run_tool(source, confirm=ids)
        text = self.everything(result.output_files[0])
        for value in ("12345678", "ana.ruiz", "987654321"):
            self.assertNotIn(value, text)
        for kept in ("Linea vecina que debe quedarse", "Contrato entre las partes", "vecino de la zona", "Escribir aqui", "Pedido 55555555", "Anexo", "Oficina"):
            self.assertIn(kept, text)
        self.assertNotIn("12345678", result.output_files[0].name)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(result.metadata["privacy"]["hidden"], 8)
        self.assertEqual(result.metadata["privacy"]["lost_neighbours"], [])
        with fitz.open(result.output_files[0]) as document:
            pixmap = document[0].get_pixmap(dpi=72)
            self.assertEqual(pixmap.pixel(110, 82), (0, 0, 0))
            self.assertEqual(pixmap.pixel(300, 82), (255, 255, 255))

    def test_a_single_place_can_be_hidden_and_the_rest_is_told(self):
        source = person(self.root / "ficha.pdf")
        ids = [item["id"] for item in self.plan(source)[0]["findings"] if item["category"] == "dni" and item["page"] == 1]
        result = self.run_tool(source, confirm=ids, same_value=False)
        with fitz.open(result.output_files[0]) as document:
            self.assertNotIn("12345678", document[0].get_text())
            self.assertIn("12345678", document[1].get_text())
        self.assertEqual(result.metadata["privacy"]["left"], 3)
        self.assertTrue(any("sigue visible en 3 lugares" in warning for warning in result.metadata["warnings"]))

    def test_only_the_properties(self):
        source = person(self.root / "ficha.pdf")
        ids = [item["id"] for item in self.plan(source)[0]["findings"] if item["place"] == "document"]
        result = self.run_tool(source, confirm=ids, same_value=False)
        with fitz.open(result.output_files[0]) as document:
            self.assertEqual(document.metadata["title"], "Ficha •••")
            self.assertEqual([entry[1] for entry in document.get_toc()], ["Caso •••", "Anexo"])
            self.assertIn("12345678", document[0].get_text())

    def test_hidden_text_and_text_outside_the_page(self):
        document = fitz.open()
        page = document.new_page()
        write(page, 72, 72, "DNI 12345678")
        write(page, 72, 120, "DNI 23456789", render_mode=3)
        write(page, 72, 160, "DNI 34567891", color=(1, 1, 1))
        write(page, 72, 900, "DNI 45678912")
        write(page, 72, 400, "DNI 56789123", oc=document.add_ocg("capa", on=False))
        write(page, 300, 300, "DNI 67891234", rotate=90)
        write(page, 72, 500, "Texto normal")
        content = page.get_contents()[-1]
        document.update_stream(content, document.xref_stream(content) + b"\nq BT /Span <</ActualText (DNI 78912345)>> BDC /helv 11 Tf 1 0 0 1 72 200 Tm (xyz) Tj EMC ET Q")
        page.set_cropbox(fitz.Rect(20, 20, 500, 380))
        page.set_rotation(90)
        source = self.root / "oculto.pdf"
        document.save(source)
        document.close()
        entry = self.plan(source)[0]
        self.assertEqual(len(entry["findings"]), 7)
        self.assertTrue(entry["hidden_layers"])
        result = self.run_tool(source, categories=["dni"])
        text = self.everything(result.output_files[0])
        self.assertIn("Texto normal", text)
        for value in ("12345678", "23456789", "34567891", "45678912", "56789123", "67891234", "78912345"):
            self.assertNotIn(value, text)

    def test_values_split_in_pieces(self):
        document = fitz.open()
        page = document.new_page()
        write(page, 72, 72, "DNI 1234")
        write(page, 72 + fitz.get_text_length("DNI 1234", fontsize=11), 72, "5678", fontname="hebo")
        page.insert_textbox(fitz.Rect(72, 100, 300, 160), "Escribe a maria.lopez@\nexample.org hoy", fontsize=11)
        write(page, 72, 200, "DNI")
        write(page, 200, 200, "Nombre")
        for row, number in enumerate(("11112222", "33334444")):
            write(page, 72, 220 + 20 * row, number)
            write(page, 200, 220 + 20 * row, "Persona")
        source = self.root / "partido.pdf"
        document.save(source)
        document.close()
        texts = [item["text"].replace("\n", "") for item in self.plan(source)[0]["findings"]]
        self.assertEqual(sorted(texts), ["11112222", "12345678", "33334444", "maria.lopez@example.org"])
        text = self.everything(self.run_tool(source, categories=["dni", "email"]).output_files[0])
        for piece in ("1234", "5678", "maria", "example", "11112222", "33334444"):
            self.assertNotIn(piece, text)
        self.assertIn("hoy", text)
        self.assertIn("Persona", text)

    def test_own_words_and_the_ones_not_found(self):
        source = person(self.root / "ficha.pdf")
        entry = self.plan(source, private_words=["LINEA vecina", "No Aparece"])[0]
        self.assertEqual(entry["missing_words"], [1])
        self.assertEqual([item["text"] for item in entry["findings"] if item["category"] == "custom"], ["Linea vecina"])
        text = self.everything(self.run_tool(source, private_words=["LINEA vecina"]).output_files[0])
        self.assertNotIn("vecina", text)
        self.assertIn("que debe quedarse", text)
        self.assertIn("12345678", text)

    def test_the_confirmation_belongs_to_the_reviewed_file(self):
        source, other = person(self.root / "ficha.pdf"), person(self.root / "otra.pdf")
        ids = [item["id"] for item in self.plan(source)[0]["findings"]]
        result = self.run_tool(source, other, confirm=ids)
        self.assertEqual([len(item["output_files"]) for item in result.metadata["items"]], [1, 0])
        self.assertIn("no se creó una copia", result.metadata["items"][1]["note"])
        with fitz.open(source) as document:
            document[0].insert_text((72, 700), "cambio")
            document.saveIncr()
        with self.assertRaisesRegex(ValueError, "cambió después de revisarlo"):
            self.run_tool(source, confirm=ids)
        with self.assertRaisesRegex(ValueError, "Confirma al menos un dato"):
            self.run_tool(source, confirm=[])

    def test_nothing_is_delivered_when_a_value_survives(self):
        source = person(self.root / "ficha.pdf")
        with patch.object(pdf_privacy.PDFEditorProcessor, "_apply_true_redactions", staticmethod(lambda _page, _items: None)):
            with self.assertRaisesRegex(RuntimeError, "No se pudo quitar por completo") as caught:
                self.run_tool(source, categories=["dni"])
        self.assertNotIn("12345678", str(caught.exception))
        self.assertEqual(list((self.root / "salida").rglob("*.pdf")), [])

    def test_attachments_are_not_copied_and_protected_files_are_explained(self):
        source = person(self.root / "ficha.pdf")
        with fitz.open(source) as document:
            document.embfile_add("datos.txt", b"DNI 12345678")
            document[0].add_file_annot((300, 300), b"DNI 12345678", "nota.txt")
            document.save(self.root / "adjuntos.pdf")
            document.save(self.root / "clave.pdf", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="prueba", owner_pw="otra")
        attached, locked = self.plan(self.root / "adjuntos.pdf", self.root / "clave.pdf")
        self.assertEqual(attached["attachments"], 2)
        self.assertIn("contraseña", locked["error"])
        result = self.run_tool(self.root / "adjuntos.pdf", self.root / "clave.pdf", categories=["dni"])
        self.assertEqual(result.metadata["failed_count"], 1)
        self.assertNotIn("12345678", self.everything(result.output_files[0]))
        with fitz.open(result.output_files[0]) as document:
            self.assertEqual(document.embfile_count(), 0)
        self.assertTrue(any("adjuntos" in warning for warning in result.metadata["items"][0]["warnings"]))

    def test_fonts_that_confuse_hyphens_and_spaces(self):
        arial = Path("C:/Windows/Fonts/arial.ttf")
        if not arial.exists():
            self.skipTest("Arial is not installed")
        lines = [
            "Celular: 999-888-777", "Otro celular: 988 777 666", "Cuenta: 193-1234567-0-89", "CCI 002-193-001234567089-12",
            "Tarjeta 4111-1111-1111-1111", "Correo: ana-lopez@example.com", "Firma Ana Paz-Soto ante todos",
        ]
        document = fitz.open()
        page = document.new_page()
        page.insert_font(fontname="arial", fontfile=str(arial))
        for index, line in enumerate(lines):
            page.insert_text((60, 80 + index * 30), line, fontname="arial", fontsize=11)
        page.insert_text((60, 80 + len(lines) * 30), "Importe 1-2", fontname="arial", fontsize=11)
        source = self.root / "arial.pdf"
        document.save(source)
        document.close()
        with fitz.open(source) as document:
            text = document[0].get_text()
            self.assertTrue({"\u00ad", "\u00a0"} & set(text), "the font does not show the problem")
            expected = {category: [] for category in ("phone", "bank_account", "card", "email", "custom")}
        words = ["Ana Paz-Soto"]
        entry = self.plan(source, private_words=words)[0]
        for item in entry["findings"]:
            self.assertEqual(item["confidence"], "sure")
            expected[item["category"]].append(item["text"])
        self.assertEqual(expected, {
            "phone": ["999-888-777", "988 777 666"], "bank_account": ["193-1234567-0-89", "002-193-001234567089-12"], "card": ["4111-1111-1111-1111"],
            "email": ["ana-lopez@example.com"], "custom": ["Ana Paz-Soto"],
        })
        result = self.run_tool(source, confirm=[item["id"] for item in entry["findings"]], private_words=words)
        with fitz.open(result.output_files[0]) as document:
            left = personal_data.plain(document[0].get_text())
        # The label and the neighbours stay whole, so the areas are where they should be.
        self.assertEqual([line.strip() for line in left.splitlines() if line.strip()], [
            "Celular:", "Otro celular:", "Cuenta:", "CCI", "Tarjeta", "Correo:", "Firma", "ante todos", "Importe 1-2",
        ])
        self.assertEqual(result.metadata["privacy"]["lost_neighbours"], [])

    def test_values_are_the_same_with_any_hyphen_or_space(self):
        for hyphen in "-\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212":
            for space in " \u00a0\u2007\u202f":
                text = f"Celular:{space}999{hyphen}888{hyphen}777 de Ana{space}Paz"
                match = next(item for item in personal_data.detect(text) if item.category == "phone")
                self.assertEqual((match.sure, text[match.start:match.end]), (True, f"999{hyphen}888{hyphen}777"))
                values = [personal_data.custom_value("999 888 777"), personal_data.custom_value(f"ana{space}paz")]
                self.assertEqual([len(list(personal_data.SearchableText(text).find(value))) for value in values], [1, 1])
        # A soft hyphen inside a word is not seen, and the word is still there.
        self.assertTrue(list(personal_data.SearchableText("de Quis\u00adpe").find(personal_data.custom_value("Quispe"))))

    def test_notes_are_deleted_without_covering_the_page(self):
        document = fitz.open()
        page = document.new_page()
        write(page, 72, 72, "Este parrafo se resalta entero")
        mark = page.add_highlight_annot(fitz.Rect(72, 60, 230, 76))
        mark.set_info(content="Preguntar al DNI 12345678")
        mark.update()
        page.add_freetext_annot(fitz.Rect(72, 200, 300, 230), "Tel. 987654321")
        page.add_text_annot((300, 300), "Sin datos")
        source = self.root / "notas.pdf"
        document.save(source)
        document.close()
        result = self.run_tool(source, categories=["dni", "phone"])
        text = self.everything(result.output_files[0])
        self.assertNotIn("12345678", text)
        self.assertNotIn("987654321", text)
        self.assertIn("Este parrafo se resalta entero", text)
        self.assertIn("Sin datos", text)
        self.assertEqual(result.metadata["privacy"]["lost_neighbours"], [])

    def test_signatures_are_removed_and_reported(self):
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import fields, signers

        source = person(self.root / "ficha.pdf")
        signer = self_signed("Ana Inventada")
        with source.open("rb") as stream:
            signed = signers.sign_pdf(IncrementalPdfFileWriter(stream), signers.PdfSignatureMetadata(field_name="Firma"), signer, new_field_spec=fields.SigFieldSpec("Firma"))
            data = signed.getvalue()
        (self.root / "firmada.pdf").write_bytes(data)
        for categories in (["dni"], ["phone"]):
            result = self.run_tool(self.root / "firmada.pdf", categories=categories)
            self.assertEqual([item["signer"] for item in result.metadata["removed_signatures"]], ["Ana Inventada"])
            self.assertTrue(any("estaba firmado" in warning for warning in result.metadata["warnings"]))
            with fitz.open(result.output_files[0]) as document:
                self.assertFalse([widget for page in document for widget in page.widgets() if widget.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE])

    def test_a_long_document_is_analysed_in_seconds(self):
        document = fitz.open()
        for number in range(200):
            page = document.new_page()
            for line in range(45):
                write(page, 40, 50 + line * 16, f"Clausula {number}.{line} del contrato firmado por las partes en la ciudad con numero {line * 7919 + number}", fontsize=9)
            write(page, 40, 800, f"DNI {10000000 + number * 37}")
        source = self.root / "largo.pdf"
        document.save(source)
        document.close()
        started = time.perf_counter()
        self.assertEqual(len(self.plan(source)[0]["findings"]), 200)
        self.assertLess(time.perf_counter() - started, 15)


class ScanTests(PrivacyCase):
    def scan(self, name="escaneo.pdf"):
        """A page that is only a picture, with a text that the simulated reader knows."""
        picture = Image.new("RGB", (1240, 1754), "white")
        draw, font = ImageDraw.Draw(picture), ImageFont.load_default(size=30)
        for y, text in ((200, "DNI: 12345678"), (320, "Texto que se queda")):
            draw.text((150, y), text, fill="black", font=font)
        buffer = io.BytesIO()
        picture.save(buffer, "PNG")
        document = fitz.open()
        page = document.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buffer.getvalue())
        path = self.root / name
        document.save(path)
        document.close()
        ratio = 300 / 72 * 595 / 1240
        FakeOcr.lines = [(150 * ratio, 200 * ratio, "DNI: 12345678", 32 * ratio), (150 * ratio, 320 * ratio, "Texto que se queda", 32 * ratio)]
        return path

    def test_the_pixels_of_a_scan_are_removed(self):
        source = self.scan()
        with patch.object(pdf_privacy, "OcrSession", FakeOcr):
            entry = self.plan(source)[0]
            self.assertEqual([(item["place"], item["text"]) for item in entry["findings"]], [("scan", "12345678")])
            self.assertEqual(entry["scanned_pages"], [1])
            result = self.run_tool(source, confirm=[entry["findings"][0]["id"]])
        self.assertFalse(pdf_privacy._ocr_cache)
        x, y, width, height = entry["findings"][0]["areas"][0]
        with fitz.open(result.output_files[0]) as document:
            image = document.extract_image(document[0].get_images()[0][0])
            pixels = Image.open(io.BytesIO(image["image"])).convert("L")
            inside = pixels.crop((int(x * 1240) + 3, int(y * 1754) + 3, int((x + width) * 1240) - 3, int((y + height) * 1754) - 3))
            low, high = inside.getextrema()
            self.assertEqual(low, high, "the picture itself must have nothing left below the black area")
            self.assertLess(pixels.crop((150, 320, 400, 355)).getextrema()[0], 100)

    def test_pictures_without_reading_are_told(self):
        source = self.scan()

        def unavailable(_language):
            raise OcrUnavailable("no")

        with patch.object(pdf_privacy, "OcrSession", unavailable):
            entry = self.plan(source)[0]
            self.assertEqual((entry["unread_pages"], entry["unread_reason"]), ([1], "unavailable"))
            self.assertEqual([(item["category"], item["confidence"]) for item in entry["findings"]], [("unread", "possible")])
            masked = self.plan(source, preview_only=True)[0]
        self.assertTrue(any("no se leyeron" in notice for notice in masked["notices"]))
        self.assertEqual(self.plan(source, read_images=False)[0]["unread_reason"], "off")


    def test_lines_that_the_reader_skipped_can_be_hidden(self):
        source = self.scan()
        FakeOcr.lines = FakeOcr.lines[1:]
        with patch.object(pdf_privacy, "OcrSession", FakeOcr):
            entry = self.plan(source)[0]
            self.assertEqual(entry["unclear_pages"], [1])
            self.assertEqual([item["category"] for item in entry["findings"]], ["unread"])
            result = self.run_tool(source, confirm=[entry["findings"][0]["id"]])
        with fitz.open(result.output_files[0]) as document:
            pixels = Image.open(io.BytesIO(document[0].get_pixmap(dpi=150).tobytes("png"))).convert("L")
        self.assertEqual(pixels.crop((170, 215, 320, 225)).getextrema(), (0, 0))


class AgentTests(PrivacyCase):
    def test_a_stored_proposal_does_not_contain_the_values(self):
        source = person(self.root / "ficha.pdf")
        plan = self.plan(source, preview_only=True, private_words=["Linea vecina"])[0]
        text = json.dumps(plan, ensure_ascii=False)
        for value in ("12345678", "ana.ruiz", "987654321", "vecina"):
            self.assertNotIn(value, text)
        dni = next(item for item in plan["findings"] if item["category"] == "dni")
        self.assertEqual((dni["value"], dni["places"], dni["pages"]), ("••••••78", 4, [1, 2]))
        result = self.run_tool(source, confirm=[dni["id"]])
        self.assertNotIn("12345678", self.everything(result.output_files[0]))

    def test_the_history_never_receives_personal_data(self):
        source = person(self.root / "ficha.pdf")
        store = JobStore(self.root / "jobs.sqlite3")
        manager = JobManager(store)
        self.addCleanup(manager.shutdown)
        ids = [item["id"] for item in self.plan(source, private_words=["Linea vecina"])[0]["findings"]]
        job = manager.enqueue(TOOL, [str(source)], {"confirm": ids, "private_words": ["Linea vecina"]}, output_folder=self.root / "salida")
        manager.wake()
        limit = time.time() + 30
        while store.get_job(job["id"])["status"] not in {"completed", "failed"} and time.time() < limit:
            time.sleep(0.05)
        saved = store.get_job(job["id"])
        self.assertEqual(saved["status"], "completed", saved["error"])
        self.assertEqual(saved["metadata"]["privacy"]["by_category"]["custom"], 1)
        for value in ("12345678", "ana.ruiz", "987654321", "vecina"):
            self.assertNotIn(value, json.dumps(saved, ensure_ascii=False))

    def test_mcp_preview_and_confirmation(self):
        source = person(self.root / "ficha.pdf")
        store = JobStore(self.root / "jobs.sqlite3")
        store.add_approved_folder(self.root)
        server, manager = create_server(store)
        self.addCleanup(manager.shutdown)

        def call(**arguments):
            handler = server.get_request_handler("tools/call").handler
            return asyncio.run(handler(None, SimpleNamespace(name=f"run_{TOOL}", arguments=arguments))).structured_content

        preview = call(input_files=[str(source)], preview_only=True, wait_seconds=30)
        self.assertEqual(preview["output_files"], [])
        findings = preview["plan"]["files"][0]["findings"]
        self.assertNotIn("12345678", json.dumps(preview))
        done = call(input_files=[str(source)], confirm=[item["id"] for item in findings if item["category"] == "dni"], wait_seconds=30)
        self.assertEqual(done["status"], "completed", done)
        self.assertEqual(done["details"][0]["privacy"]["hidden"], 4)
        self.assertNotIn("12345678", self.everything(done["output_files"][0]))

    def test_command_line_preview(self):
        source = person(self.root / "ficha.pdf")
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            code = cli(["run", TOOL, str(source), "--set", "preview_only=true", "--output", str(self.root / "salida"), "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["output_files"], [])


if __name__ == "__main__":
    unittest.main()
