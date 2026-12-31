"""Signing through Windows, with certificates that exist only in the memory of this process.

The real store of the computer is never opened: ``open_store`` is replaced for the whole module, and the keys are
imported with PKCS12_NO_PERSIST_KEY, so Windows does not write them anywhere. No card is used.
"""

from __future__ import annotations

import contextlib
import ctypes
import datetime
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import pymupdf
from asn1crypto import tsp
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import AuthorityInformationAccessOID, ExtendedKeyUsageOID, NameOID, ObjectIdentifier
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.pdf_utils.reader import PdfFileReader
from pyhanko.sign import fields, signers, timestamps
from pyhanko.sign.validation import validate_pdf_signature
from pyhanko_certvalidator import ValidationContext

from src.agent_cli import main as cli
from src.core.job_queue import SECRET_PARAMETERS, JobManager, JobStore
from src.core.models import OperationRequest
from src.core.operation_registry import OperationRegistry
from src.core.operation_service import OperationService
from src.processors import pdf_signature, windows_certificates
from src.processors.pdf_editor_processor import PDFEditorProcessor
from src.utils.file_manager import OutputManager

WINDOWS = sys.platform == "win32"
PASSWORD = "clave-de-prueba"
NOW = datetime.datetime.now(datetime.timezone.utc)
_guards: list = []


def _refuse_store(name: str):
    raise AssertionError(f"The real store {name} must not be opened")


def setUpModule():
    real_connect = socket.socket.connect

    def local_only(self, address):
        if address[0] not in ("127.0.0.1", "::1"):
            raise AssertionError(f"Unexpected connection to {address}")
        return real_connect(self, address)

    real_lookup = socket.getaddrinfo

    def local_lookup(host, *arguments, **options):
        if host not in ("127.0.0.1", "localhost", None):
            raise AssertionError(f"Unexpected lookup of {host}")
        return real_lookup(host, *arguments, **options)

    for guard in (
        mock.patch.object(windows_certificates, "open_store", _refuse_store),
        mock.patch.object(windows_certificates, "application_window", lambda: 0),
        mock.patch("oscrypto.trust_list.get_list", side_effect=AssertionError("The system trust list must not be read")),
        mock.patch.object(socket.socket, "connect", local_only),
        mock.patch.object(socket, "getaddrinfo", local_lookup),
    ):
        guard.start()
        _guards.append(guard)


def tearDownModule():
    for guard in reversed(_guards):
        guard.stop()


def _issue(name: str, *, key=None, issuer=None, usage=("digital_signature", "content_commitment"), extended=(), start=-1, end=30, ca=False):
    """(certificate, key), signed by ``issuer`` or by itself. It names servers that nobody may contact."""
    key = key or rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    flags = ("digital_signature", "content_commitment", "key_encipherment", "data_encipherment", "key_agreement", "key_cert_sign", "crl_sign", "encipher_only", "decipher_only")
    signer, signer_key = issuer or (None, key)
    builder = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(signer.subject if signer else subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(NOW + datetime.timedelta(days=start)).not_valid_after(NOW + datetime.timedelta(days=end))
        .add_extension(x509.BasicConstraints(ca, None), True)
        .add_extension(x509.CRLDistributionPoints([x509.DistributionPoint([x509.UniformResourceIdentifier("http://crl.invalid/lista.crl")], None, None, None)]), False)
        .add_extension(x509.AuthorityInformationAccess([
            x509.AccessDescription(AuthorityInformationAccessOID.OCSP, x509.UniformResourceIdentifier("http://ocsp.invalid/")),
            x509.AccessDescription(AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier("http://ca.invalid/ca.crt")),
        ]), False)
    )
    if usage is not None:
        builder = builder.add_extension(x509.KeyUsage(**{flag: flag in usage for flag in flags}), True)
    if extended:
        builder = builder.add_extension(x509.ExtendedKeyUsage(list(extended)), False)
    return builder.sign(signer_key, hashes.SHA256()), key


def _identifier(certificate: x509.Certificate) -> str:
    return certificate.fingerprint(hashes.SHA256()).hex()


class MemoryStores:
    """Stands for the stores of a user. Everything disappears when it is closed."""

    def __init__(self, personal=(), intermediate=(), legacy=False):
        self.crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
        self.crypt32.CertOpenStore.restype = self.crypt32.PFXImportCertStore.restype = self.crypt32.CertDuplicateStore.restype = ctypes.c_void_p
        self.crypt32.CertOpenStore.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, wintypes.DWORD, ctypes.c_void_p)
        self.crypt32.CertDuplicateStore.argtypes = (ctypes.c_void_p,)
        self.crypt32.CertCloseStore.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        self.crypt32.CertAddStoreToCollection.argtypes = (ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD)
        self.crypt32.PFXImportCertStore.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD)
        self.crypt32.CertAddEncodedCertificateToStore.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.c_char_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
        collection, memory = 11, 2
        self.legacy = legacy
        self.personal = self.crypt32.CertOpenStore(collection, 0, 0, 0, None)
        self.intermediate = self.crypt32.CertOpenStore(memory, 0, 0, 0, None)
        self.members = [self._import(certificate, key) for certificate, key in personal]
        for member in self.members:
            assert self.crypt32.CertAddStoreToCollection(self.personal, member, 0, 0)
        for certificate, _ in intermediate:
            self.add_public(self.intermediate, certificate)
        self.opened: list[str] = []

    def _import(self, certificate, key):
        class Blob(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_char_p)]

        # The encryption that every version of Windows understands.
        protection = serialization.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(2000).key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC).hmac_hash(hashes.SHA1()).build(PASSWORD.encode())
        data = pkcs12.serialize_key_and_certificates(b"prueba", key, certificate, None, protection)
        no_persist, always_cng = 0x8000, 0x200
        store = self.crypt32.PFXImportCertStore(ctypes.byref(Blob(len(data), data)), PASSWORD, no_persist | (0 if self.legacy else always_cng))
        assert store, hex(ctypes.get_last_error())
        return store

    def add_public(self, store, certificate):
        data = certificate.public_bytes(serialization.Encoding.DER)
        assert self.crypt32.CertAddEncodedCertificateToStore(store, 1, data, len(data), 4, None)

    def __call__(self, name):
        self.opened.append(name)
        return self.crypt32.CertDuplicateStore({"MY": self.personal, "CA": self.intermediate}[name]) if name != "ROOT" else None

    def close(self):
        # CERT_CLOSE_STORE_CHECK_FLAG: Windows complains when a certificate of the store was not released.
        assert self.crypt32.CertCloseStore(self.personal, 2), "a certificate or store was not released"
        for store in (*self.members, self.intermediate):
            assert self.crypt32.CertCloseStore(store, 2), "a certificate or store was not released"


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="everend-windows-", ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.count = 0

    def _path(self) -> Path:
        self.count += 1
        return self.root / f"archivo-{self.count}.pdf"

    def _pdf(self, pages: int = 3, rotation: int = 0) -> Path:
        path = self._path()
        with pymupdf.open() as document:
            for number in range(pages):
                page = document.new_page(width=400, height=500)
                page.insert_text((50, 50), f"Pagina {number + 1}")
                page.set_rotation(rotation)
            document.save(path)
        return path

    def _stores(self, *personal, intermediate=(), legacy=False) -> MemoryStores:
        stores = MemoryStores(personal, intermediate, legacy)
        self.addCleanup(stores.close)
        patch = mock.patch.object(windows_certificates, "open_store", stores)
        patch.start()
        self.addCleanup(patch.stop)
        return stores

    def _sign(self, source: Path, certificate, **settings) -> Path:
        output = self._path()
        self.result = pdf_signature.sign(source, output, {"source": "windows", "certificate_id": _identifier(certificate), "visible": False, **settings})
        return output

    def _statuses(self, path: Path) -> list[str]:
        """The review of the app, after checking that pyHanko agrees by itself."""
        with path.open("rb") as source:
            for item in PdfFileReader(source, strict=False).embedded_signatures:
                status = validate_pdf_signature(item, ValidationContext(trust_roots=[item.signer_cert], allow_fetching=False))
                self.assertTrue(status.intact and status.valid, item.field_name)
        return [item["status"] for item in pdf_signature.inspect_signatures(path)]

    def _run(self, files, from_person=True, **parameters):
        service = OperationService(OutputManager(self.root / "salida", create_subfolders=False))
        return service.run(OperationRequest("sign_pdf", files, parameters, self.root / "salida", from_person))

    def _p12(self, name="Ana Peña") -> Path:
        certificate, key = _issue(name)
        path = self.root / "ana.p12"
        path.write_bytes(pkcs12.serialize_key_and_certificates(b"t", key, certificate, None, serialization.BestAvailableEncryption(PASSWORD.encode())))
        return path


@unittest.skipUnless(WINDOWS, "needs Windows")
class Listing(Case):
    def test_only_usable_certificates_and_the_one_for_signing_first(self):
        smart_card_logon = ObjectIdentifier("1.3.6.1.4.1.311.20.2.2")
        entering = _issue("Ana AUT", usage=("digital_signature",), extended=(ExtendedKeyUsageOID.CLIENT_AUTH, smart_card_logon))
        signing = _issue("Ana FIR", usage=("content_commitment",))
        mail = _issue("Correo", usage=("digital_signature",), extended=(ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.EMAIL_PROTECTION))
        old, future = _issue("Vieja", start=-60, end=-30), _issue("Futura", start=5)
        cipher, authority = _issue("Cifrado", usage=("key_encipherment",)), _issue("Autoridad", usage=("digital_signature", "key_cert_sign"), ca=True)
        stores = self._stores(entering, old, cipher, mail, signing, authority, future)
        stores.add_public(stores.members[0], _issue("Sin clave")[0])
        listed = windows_certificates.list_certificates()
        self.assertTrue(listed["available"])
        self.assertEqual([(item["name"], item["purpose"], item["status"]) for item in listed["certificates"]], [
            ("Ana FIR", "signature", "valid"), ("Correo", "general", "valid"), ("Ana AUT", "authentication", "valid"), ("Futura", "signature", "not_yet_valid"), ("Vieja", "signature", "expired"),
        ])
        first = listed["certificates"][0]
        self.assertEqual((first["id"], first["issuer"], first["key_usage"]), (_identifier(signing[0]), "Ana FIR", ["non_repudiation"]))
        self.assertEqual(datetime.datetime.fromisoformat(first["valid_to"]), signing[0].not_valid_after_utc)
        self.assertEqual(stores.opened, ["MY"])
        json.dumps(listed)

    def test_listing_never_opens_a_key(self):
        self._stores(_issue("Ana"))
        api = windows_certificates._api()
        with mock.patch.object(api, "crypt32", wraps=api.crypt32) as crypt32, mock.patch.object(api, "ncrypt", wraps=api.ncrypt) as ncrypt, mock.patch.object(api, "advapi32", wraps=api.advapi32) as advapi32:
            self.assertEqual(len(windows_certificates.list_certificates()["certificates"]), 1)
        self.assertEqual({call[0] for call in crypt32.mock_calls}, {"CertEnumCertificatesInStore", "CertGetCertificateContextProperty", "CertCloseStore"})
        self.assertEqual((ncrypt.mock_calls, advapi32.mock_calls), ([], []))

    def test_the_driver_name_tells_whether_it_is_a_card(self):
        for provider, place in (("Microsoft Smart Card Key Storage Provider", "card"), ("Microsoft Base Smart Card Crypto Provider", "card"), ("eToken Base Cryptographic Provider", "card"),
                                ("Microsoft Software Key Storage Provider", "computer"), ("Fabricante CSP", "unknown"), (None, "unknown")):
            self.assertEqual(windows_certificates._key_place(provider), place, provider)

    def test_the_driver_is_read_from_the_certificate(self):
        # Only a note on a certificate in memory: that card does not exist and nobody looks for it.
        stores = self._stores()
        stores.add_public(stores.intermediate, _issue("En tarjeta")[0])
        api = windows_certificates._api()
        api.crypt32.CertSetCertificateContextProperty.argtypes = (ctypes.POINTER(windows_certificates._CertContext), wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
        note = windows_certificates._KeyProviderInfo("ninguno", "Microsoft Smart Card Key Storage Provider", 0, 0, 0, None, 0)
        context = api.crypt32.CertEnumCertificatesInStore(stores.intermediate, None)
        self.assertTrue(api.crypt32.CertSetCertificateContextProperty(context, 2, 0, ctypes.byref(note)))
        api.crypt32.CertFreeCertificateContext(context)
        listed = windows_certificates.list_certificates(lambda _name: stores("CA"))
        self.assertEqual([(item["name"], item["key_place"]) for item in listed["certificates"]], [("En tarjeta", "card")])

    def test_the_app_asks_through_the_bridge(self):
        from src.bridge.cli import BridgeServer

        self._stores(_issue("Ana"))
        server, answers, done = BridgeServer(), [], threading.Event()
        self.addCleanup(server.shutdown)
        server.emit = lambda answer: (answers.append(answer), done.set())
        server.handle({"id": "1", "command": "list_certificates"})
        self.assertTrue(done.wait(20))
        self.assertEqual([item["name"] for item in answers[0]["certificate_list"]["certificates"]], ["Ana"])


class OtherSystems(Case):
    def test_empty_list_with_a_reason(self):
        with mock.patch.object(windows_certificates.sys, "platform", "linux"):
            listed = windows_certificates.list_certificates()
            self.assertEqual((listed["available"], listed["certificates"]), (False, []))
            self.assertIn("solo se pueden usar en Windows", listed["reason"])
            with self.assertRaisesRegex(windows_certificates.CertificateError, "Windows"):
                windows_certificates.load_signer("00")


@unittest.skipUnless(WINDOWS, "needs Windows")
class Signing(Case):
    def test_rsa_and_elliptic_curves(self):
        for name, key in (("RSA 2048", None), ("RSA 3072", rsa.generate_private_key(public_exponent=65537, key_size=3072)), ("P-256", ec.generate_private_key(ec.SECP256R1())), ("P-384", ec.generate_private_key(ec.SECP384R1()))):
            with self.subTest(name):
                certificate, key = _issue(name, key=key)
                self._stores((certificate, key))
                output = self._sign(self._pdf(), certificate, visible=True)
                self.assertEqual(self._statuses(output), ["intact"])
                self.assertEqual((self.result["signer"], self.result["warnings"], self.result["timestamped"]), (name, [], False))
                damaged = self._path()
                data = output.read_bytes()
                damaged.write_bytes(data.replace(b"/MediaBox", b"/MediaBax", 1))
                self.assertNotEqual(damaged.read_bytes(), data)
                self.assertNotIn(pdf_signature.inspect_signatures(damaged)[0]["status"], pdf_signature.SOUND)
                with pymupdf.open(output) as document:
                    document[0].insert_text((50, 90), "DESPUES")
                    document.save(output, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
                self.assertEqual([item["status"] for item in pdf_signature.inspect_signatures(output)], ["altered"])

    def test_pss(self):
        certificate, key = _issue("Ana")
        stores = self._stores((certificate, key))
        with windows_certificates.load_signer(_identifier(certificate), stores, prefer_pss=True) as signer:
            output = self._path()
            pdf_signature.sign(self._pdf(), output, {"visible": False}, signer=signer)
        self.assertEqual(self._statuses(output), ["intact"])
        with output.open("rb") as source:
            mechanism = PdfFileReader(source).embedded_signatures[0].signer_info["signature_algorithm"]["algorithm"].native
        self.assertEqual(mechanism, "rsassa_pss")

    def test_legacy_drivers(self):
        """The CryptoAPI path of old cards, with a key that lives only in a temporary context."""
        certificate, key = _issue("Ana")
        stores = self._stores((certificate, key))
        advapi32 = windows_certificates._api().advapi32
        advapi32.CryptAcquireContextW.argtypes = (ctypes.POINTER(ctypes.c_size_t), wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
        advapi32.CryptImportKey.argtypes = (ctypes.c_size_t, ctypes.c_char_p, wintypes.DWORD, ctypes.c_size_t, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t))
        advapi32.CryptDestroyKey.argtypes = (ctypes.c_size_t,)
        provider, imported = ctypes.c_size_t(), ctypes.c_size_t()
        verify_context_silent = 0xF0000000 | 0x40
        self.assertTrue(advapi32.CryptAcquireContextW(ctypes.byref(provider), None, None, 24, verify_context_silent))
        numbers, half = key.private_numbers(), 128
        little = lambda value, size: value.to_bytes(size, "little")
        signature_key = 0x2400
        blob = (bytes([7, 2, 0, 0]) + little(signature_key, 4) + b"RSA2" + little(2048, 4) + little(65537, 4) + little(numbers.public_numbers.n, 256)
                + b"".join(little(value, half) for value in (numbers.p, numbers.q, numbers.dmp1, numbers.dmq1, numbers.iqmp)) + little(numbers.d, 256))
        self.assertTrue(advapi32.CryptImportKey(provider, blob, len(blob), 0, 0, ctypes.byref(imported)))
        try:
            with windows_certificates.load_signer(_identifier(certificate), stores) as signer:
                signer._key = (provider.value, 2, False)
                output = self._path()
                pdf_signature.sign(self._pdf(), output, {"visible": False}, signer=signer)
        finally:
            advapi32.CryptDestroyKey(imported)
            advapi32.CryptReleaseContext(provider, 0)
        self.assertEqual(self._statuses(output), ["intact"])

    def test_a_driver_too_old_for_sha256_is_explained(self):
        ana = _issue("Ana")
        self._stores(ana, legacy=True)
        with self.assertRaisesRegex(windows_certificates.CertificateError, "SHA-256"):
            self._sign(self._pdf(), ana[0])

    def test_several_signatures(self):
        ana, beto = _issue("Ana"), _issue("Beto", key=ec.generate_private_key(ec.SECP256R1()))
        self._stores(ana, beto)
        output = self._sign(self._sign(self._pdf(), ana[0], visible=True), beto[0], visible=True)
        self.assertEqual(self._statuses(output), ["extended", "intact"])

    def test_the_chain_comes_from_the_store_without_downloading(self):
        root = _issue("Raíz", ca=True, usage=("key_cert_sign",))
        middle = _issue("Intermedia", ca=True, usage=("key_cert_sign",), issuer=root)
        certificate, key = _issue("Ana", issuer=middle)
        self._stores((certificate, key), intermediate=[root, middle, _issue("Ajena", ca=True, usage=("key_cert_sign",), issuer=root)])
        output = self._sign(self._pdf(), certificate)
        with output.open("rb") as source:
            embedded = PdfFileReader(source).embedded_signatures[0]
            names = {item.subject.native["common_name"] for item in [embedded.signer_cert, *embedded.other_embedded_certs]}
        self.assertEqual(names, {"Ana", "Intermedia"})

    def test_certificates_that_should_not_sign(self):
        entering = _issue("Ana AUT", usage=("digital_signature",), extended=(ExtendedKeyUsageOID.CLIENT_AUTH,))
        old = _issue("Vieja", start=-60, end=-30)
        stores = self._stores(entering, old)
        self._sign(self._pdf(), entering[0])
        self.assertEqual(self.result["warnings"], ["key_usage"])
        with self.assertRaisesRegex(ValueError, "caducó"):
            self._sign(self._pdf(), old[0])
        with self.assertRaisesRegex(windows_certificates.CertificateError, "ya no está"):
            self._sign(self._pdf(), _issue("Otra")[0])
        self.assertEqual(set(stores.opened), {"MY", "CA", "ROOT"})

    def test_plain_errors_and_no_second_attempt(self):
        ana = _issue("Ana")
        self._stores(ana)
        cases = {0x8010006E: "canceló", 0x8010006B: "PIN no es correcto", 0x8010006C: "bloqueado", 0x80100069: "tarjeta o el token", 0x80090019: "controlador", 0x80090010: "no permite", 0x80090008: "no admite", 0x80091234: "0x80091234"}
        files = [self._pdf(), self._pdf()]
        api = windows_certificates._api()
        for code, message in cases.items():
            with self.subTest(message), mock.patch.object(api, "ncrypt", wraps=api.ncrypt) as ncrypt:
                ncrypt.NCryptSignHash = mock.Mock(return_value=code - (1 << 32))
                with self.assertRaisesRegex(RuntimeError, message):
                    self._run(files, certificate_source="windows", certificate_id=_identifier(ana[0]))
                self.assertEqual(ncrypt.NCryptSignHash.call_count, 1)
        self.assertEqual(list((self.root / "salida").iterdir()), [])

    def test_the_key_is_released(self):
        ana = _issue("Ana")
        stores = self._stores(ana)
        api = windows_certificates._api()
        for kind, owned, released in ((0xFFFFFFFF, True, ("NCryptFreeObject", (77,))), (1, True, ("CryptReleaseContext", (77, 0))), (1, False, None)):
            with mock.patch.object(api, "ncrypt") as ncrypt, mock.patch.object(api, "advapi32") as advapi32:
                with self.assertRaises(KeyError), windows_certificates.load_signer(_identifier(ana[0]), stores) as signer:
                    signer._key = (77, kind, owned)
                    raise KeyError
                signer.close()
                calls = [(call[0], call.args) for call in (*ncrypt.mock_calls, *advapi32.mock_calls)]
            self.assertEqual(calls, [released] if released else [])

    def test_the_key_and_its_window(self):
        ana = _issue("Ana")
        stores = self._stores(ana)
        api = windows_certificates._api()
        signer = windows_certificates.load_signer(_identifier(ana[0]), stores, window=lambda: 0x1234)
        with mock.patch.object(api, "crypt32", wraps=api.crypt32) as crypt32, mock.patch.object(api, "ncrypt", wraps=api.ncrypt) as ncrypt, signer:
            ncrypt.NCryptSetProperty = mock.Mock(return_value=0)
            pdf_signature.sign(self._pdf(), self._path(), {}, signer=signer)
            pdf_signature.sign(self._pdf(), self._path(), {}, signer=signer)
            self.assertEqual(crypt32.CryptAcquireCertificatePrivateKey.call_count, 1)
            flags, owner = crypt32.CryptAcquireCertificatePrivateKey.call_args.args[1:3]
            self.assertEqual((flags & 0x80, owner._obj.value, ncrypt.NCryptSetProperty.call_args.args[1]), (0x80, 0x1234, "HWND Handle"))
        signer.close()
        with self.assertRaises(ValueError):
            signer._acquire()


class Tool(Case):
    def test_several_files_with_a_certificate_file(self):
        damaged = self._path()
        damaged.write_bytes(b"no es un pdf")
        protected = self._path()
        with pymupdf.open(self._pdf()) as document:
            document.save(protected, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="abrir", owner_pw="abrir")
        files = [self._pdf(), damaged, protected, self._pdf()]
        before = [path.read_bytes() for path in files]
        result = self._run(files, certificate_source="file", certificate_path=str(self._p12()), certificate_password=PASSWORD, signature_reason="Conforme", signature_location="Lima")
        self.assertEqual([item["status"] for item in result.metadata["items"]], ["completed", "failed", "failed", "completed"])
        self.assertIn("editor", result.metadata["items"][2]["error"])
        self.assertEqual([path.read_bytes() for path in files], before)
        for output in result.output_files:
            self.assertEqual(self._statuses(output), ["intact"])
            with output.open("rb") as source:
                signature = PdfFileReader(source).embedded_signatures[0].sig_object
                self.assertEqual((signature["/Reason"], signature["/Location"]), ("Conforme", "Lima"))
        self.assertNotIn("Ana", json.dumps(result.metadata, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "certificado"):
            self._run(files[:1], certificate_source="file", certificate_path=str(self._p12()), certificate_password="otra")

    @unittest.skipUnless(WINDOWS, "needs Windows")
    def test_one_key_for_the_whole_batch(self):
        ana = _issue("Ana")
        self._stores(ana)
        api = windows_certificates._api()
        with mock.patch.object(api, "crypt32", wraps=api.crypt32) as crypt32:
            result = self._run([self._pdf(), self._pdf(), self._pdf()], certificate_source="windows", certificate_id=_identifier(ana[0]))
        self.assertEqual(crypt32.CryptAcquireCertificatePrivateKey.call_count, 1)
        self.assertEqual([self._statuses(output) for output in result.output_files], [["intact"]] * 3)

    def test_the_stamp_goes_to_the_chosen_page_and_corner(self):
        settings = {"certificate_source": "file", "certificate_path": str(self._p12()), "certificate_password": PASSWORD, "visible": True}
        corners = {"bottom_left": (0, 1), "bottom_right": (1, 1), "top_left": (0, 0), "top_right": (1, 0)}
        for rotation in (0, 90):
            for (corner, (right, bottom)), (page, index) in zip(corners.items(), (("first", 0), ("last", 2), (2, 1), ("last", 2))):
                with self.subTest(rotation=rotation, corner=corner):
                    output = self._run([self._pdf(rotation=rotation)], stamp_page=page, stamp_corner=corner, **settings).output_files[0]
                    self.assertEqual(pdf_signature.inspect_signatures(output)[0]["page_index"], index)
                    with pymupdf.open(output) as document:
                        # The stamp as it is drawn: dark pixels in that corner and nowhere else.
                        pixmap = document[index].get_pixmap(colorspace=pymupdf.csGRAY)
                        width, height = pixmap.width, pixmap.height
                        dark = [(x, y) for y in range(height) for x in range(width) if pixmap.pixel(x, y)[0] < 200]
                        stamp = pymupdf.Rect(36 if not right else width - 216, 36 if not bottom else height - 90, 216 if not right else width - 36, 90 if not bottom else height - 36)
                        inside = [point for point in dark if point in stamp]
                        self.assertGreater(len(inside), 300)
                        self.assertGreater(max(x for x, _ in inside) - min(x for x, _ in inside), 150)
        with self.assertRaisesRegex(ValueError, "no tiene la página 9: tiene 3"):
            self._run([self._pdf()], stamp_page=9, **settings)

    def test_a_second_stamp_does_not_cover_the_first(self):
        settings = {"certificate_source": "file", "certificate_path": str(self._p12()), "certificate_password": PASSWORD, "visible": True, "stamp_page": "last", "stamp_corner": "bottom_right"}
        for rotation in (0, 90):
            first = self._run([self._pdf(rotation=rotation)], **settings).output_files[0]
            second = self._run([first], **settings).output_files[0]
            self.assertEqual(self._statuses(second), ["extended", "intact"])
            with pymupdf.open(second) as document:
                one, two = [widget.rect for widget in document[2].widgets()]
            self.assertFalse(one.intersects(two))

    def test_a_certified_document_is_explained(self):
        path, certificate = self._path(), self._p12()
        signer = signers.SimpleSigner.load_pkcs12(str(certificate), passphrase=PASSWORD.encode())
        with self._pdf().open("rb") as original, path.open("wb") as target:
            signers.sign_pdf(IncrementalPdfFileWriter(original), signers.PdfSignatureMetadata(field_name="Ana", certify=True, docmdp_permissions=fields.MDPPerm.NO_CHANGES), signer=signer, output=target)
        with self.assertRaisesRegex(ValueError, "certificado y no admite ningún cambio"):
            self._run([path], certificate_source="file", certificate_path=str(certificate), certificate_password=PASSWORD)

    def test_reviewing_accepts_several_files(self):
        definition = OperationRegistry.get("review_signatures")
        self.assertIsNone(definition.max_files)
        self.assertTrue(definition.supports([Path("a.pdf"), Path("b.pdf"), Path("c.pdf")]))


class OnlyAPerson(Case):
    def _refused(self):
        return self.assertRaisesRegex(PermissionError, "solo la puede hacer una persona")

    def test_no_entry_point_for_agents(self):
        from src.mcp.server import all_mcp_tools, create_server, operation_tool

        source = self._pdf()
        parameters = {"certificate_source": "file", "certificate_path": str(self._p12()), "certificate_password": PASSWORD}
        self.assertNotIn("run_sign_pdf", {tool["name"] for tool in all_mcp_tools()})
        with self._refused():
            operation_tool("sign_pdf")
        with self._refused():
            self._run([source], from_person=False, **parameters)
        store = JobStore(self.root / "jobs.sqlite3")
        _, manager = create_server(store)
        self.addCleanup(manager.shutdown)
        with self._refused():
            manager.enqueue("sign_pdf", [str(source)], parameters)
        self.assertEqual(store.list_jobs(), [])
        # A job written straight into the shared queue has no person behind it either.
        store.enqueue("sign_pdf", [str(source)], parameters, "colado", output_folder=self.root / "salida")
        manager.wake()
        self.assertEqual(self._finished(store, "colado")["status"], "failed")
        self.assertIn("solo la puede hacer una persona", store.get_job("colado")["error"])

        for arguments in (["run", "sign_pdf", str(source), "--json"], ["describe", "sign_pdf", "--json"], ["tools", "--json"]):
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                code = cli(arguments)
            answer = json.loads(printed.getvalue())
            if arguments[0] == "tools":
                self.assertNotIn("sign_pdf", {item["operation_id"] for item in answer["operations"]})
            else:
                self.assertNotEqual(code, 0)
                self.assertIn("solo la puede hacer una persona", answer["error"])

    @staticmethod
    def _finished(store, identifier):
        waiting = threading.Event()
        for _ in range(200):
            job = store.get_job(identifier)
            if job["status"] not in {"queued", "running"}:
                return job
            waiting.wait(0.1)
        raise AssertionError("The job did not finish")

    def test_the_history_does_not_say_who_or_with_what(self):
        store = JobStore(self.root / "jobs.sqlite3")
        manager = JobManager(store)
        self.addCleanup(manager.shutdown)
        secrets = {"certificate_path": str(self._p12()), "certificate_password": PASSWORD, "certificate_id": "ab" * 32, "signature_reason": "Motivo-privado", "signature_location": "Lugar-privado", "tsa_url": ""}
        self.assertLessEqual(set(secrets), SECRET_PARAMETERS)
        manager.enqueue("sign_pdf", [str(self._pdf())], {"certificate_source": "file", "visible": True, **secrets}, "firma", output_folder=self.root / "salida", from_person=True)
        manager.wake()
        job = self._finished(store, "firma")
        self.assertEqual(job["status"], "completed", job["error"])
        self.assertEqual(self._statuses(Path(job["output_files"][0])), ["intact"])
        saved = json.dumps(job, ensure_ascii=False)
        for text in (PASSWORD, "ana.p12", "ab" * 32, "Motivo-privado", "Lugar-privado", "Ana Peña"):
            self.assertNotIn(text, saved)


class Timestamps(Case):
    """A timestamp server that runs in this computer, for this test only."""

    def _server(self, answer) -> str:
        requests: list[bytes] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                requests.append(body)
                answer(self, body)

            def log_message(self, *_arguments):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.requests = requests
        return f"http://127.0.0.1:{server.server_port}/tsa"

    @staticmethod
    def _reply(handler, status, content=b"", **headers):
        handler.send_response(status)
        for name, value in headers.items():
            handler.send_header(name.replace("_", "-"), value)
        handler.send_header("Content-Length", str(len(content)))
        handler.end_headers()
        handler.wfile.write(content)

    def _authority(self):
        signer = signers.SimpleSigner.load_pkcs12(str(self._p12("Hora")), passphrase=PASSWORD.encode())
        return timestamps.DummyTimeStamper(signer.signing_cert, signer.signing_key)

    def _parameters(self, url):
        return {"certificate_source": "file", "certificate_path": str(self._p12()), "certificate_password": PASSWORD, "tsa_url": url}

    def test_the_server_gets_only_a_fingerprint(self):
        authority = self._authority()
        url = self._server(lambda handler, body: self._reply(handler, 200, authority.request_tsa_response(tsp.TimeStampReq.load(body)).dump(), Content_Type="application/timestamp-reply; charset=binary"))
        source = self._pdf()
        result = self._run([source], **self._parameters(url))
        self.assertEqual(result.metadata["signing"], {"timestamped": True, "warnings": ["tsa_unencrypted"]})
        self.assertEqual(self._statuses(result.output_files[0]), ["intact"])
        self.assertTrue(pdf_signature.inspect_signatures(result.output_files[0])[0]["timestamped"])
        for body in self.requests:
            request = tsp.TimeStampReq.load(body)
            self.assertEqual(len(request["message_imprint"]["hashed_message"].native), 32)
            self.assertLess(len(body), 100)

    def test_off_unless_asked(self):
        with mock.patch.object(pdf_signature, "_timestamp_client", side_effect=AssertionError("no server was typed")):
            result = self._run([self._pdf()], **self._parameters(""))
        self.assertFalse(result.metadata["signing"]["timestamped"])

    def test_a_failure_never_leaves_a_signature_without_it(self):
        elsewhere: list[str] = []
        cases = {
            "error": lambda handler, _body: self._reply(handler, 500),
            "page": lambda handler, _body: self._reply(handler, 200, b"<html>", Content_Type="text/html"),
            "nonsense": lambda handler, _body: self._reply(handler, 200, b"nada", Content_Type="application/timestamp-reply"),
            "redirection": lambda handler, _body: (elsewhere.append(handler.path), self._reply(handler, 307, Location="/otro")),
        }
        for name, answer in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "no se guardó la firma"):
                self._run([self._pdf()], **self._parameters(self._server(answer)))
        self.assertEqual(elsewhere, ["/tsa"])
        with self.assertRaisesRegex(ValueError, "no se guardó la firma"):
            self._run([self._pdf()], **self._parameters("http://127.0.0.1:9/tsa"))
        self.assertEqual(list((self.root / "salida").iterdir()), [])

    def test_a_timestamp_of_something_else_is_refused(self):
        authority = self._authority()

        def answer(handler, body):
            request = tsp.TimeStampReq.load(body)
            request["message_imprint"]["hashed_message"] = b"x" * 32
            self._reply(handler, 200, authority.request_tsa_response(request).dump(), Content_Type="application/timestamp-reply")

        with self.assertRaisesRegex(ValueError, "no se guardó la firma"):
            self._run([self._pdf()], **self._parameters(self._server(answer)))
        self.assertEqual(list((self.root / "salida").iterdir()), [])

    @unittest.skipUnless(WINDOWS, "needs Windows")
    def test_the_server_answers_before_the_pin_is_asked(self):
        ana = _issue("Ana")
        self._stores(ana)
        api = windows_certificates._api()
        with mock.patch.object(api, "crypt32", wraps=api.crypt32) as crypt32, self.assertRaises(ValueError):
            self._run([self._pdf()], certificate_source="windows", certificate_id=_identifier(ana[0]), tsa_url=self._server(lambda handler, _body: self._reply(handler, 503)))
        crypt32.CryptAcquireCertificatePrivateKey.assert_not_called()


@unittest.skipUnless(WINDOWS, "needs Windows")
class FromTheEditor(Case):
    def test_the_same_signature_settings_choose_the_source(self):
        ana = _issue("Ana")
        self._stores(ana)
        source, output = self._pdf(), self._path()
        processor = PDFEditorProcessor()
        details = processor.inspect(source)
        manifest = {"schema_version": 1, "source": {"path": str(source), "fingerprint": details["fingerprint"]}, "pages": [{**page, "kind": "source"} for page in details["pages"]],
                    "objects": [], "document_operations": {}, "export_options": {}}
        result = processor.export(source, output, manifest, signature={"enabled": True, "source": "windows", "certificate_id": _identifier(ana[0]), "visible": True, "page_index": 1})
        self.assertEqual(result["signature"]["signer"], "Ana")
        self.assertEqual(self._statuses(output), ["intact"])


if __name__ == "__main__":
    unittest.main()
