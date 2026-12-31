"""Digital signatures of a PDF: review them, remove the ones a change invalidates, and sign.

Nothing here uses the network, except a timestamp server that the person typed. Certificates installed in
Windows are only read when the person chooses to sign with one (see windows_certificates.py). The review tells whether a document changed after it was signed. It does
not check who really owns the certificate, so no result may be presented as a proof of legal validity.
"""

from __future__ import annotations

import contextlib
import datetime
import html
import io
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]


DEFAULT_FIELD_NAME = "EverendSignature"
DEFAULT_STAMP_LABEL = "Firmado digitalmente por"
STAMP_SIZE = (180.0, 54.0)
STAMP_MARGIN = 36.0

# States of a signature, from the most to the least reliable.
INTACT = "intact"  # The file is exactly the one that was signed.
EXTENDED = "extended"  # Something the signature allows was added later: another signature, a filled field.
ALTERED = "altered"  # The signed part is there, but the document was changed afterwards.
BROKEN = "broken"  # The content does not match what was signed.
UNREADABLE = "unreadable"  # It could not be checked.
SOUND = frozenset({INTACT, EXTENDED})

_CERTIFICATION = {1: "no_changes", 2: "fill_forms", 3: "annotate"}


class PasswordNeededError(PermissionError):
    """The document cannot be read without its password."""


class SignaturesAffectedError(ValueError):
    """The export would invalidate signatures and nobody chose what to do with them."""


class TimestampError(ValueError):
    """The timestamp server did not give a usable answer, so nothing was signed."""

    def __init__(self) -> None:
        super().__init__("El servidor de sello de tiempo no dio una respuesta válida, así que no se guardó la firma. Vuelve a intentarlo, revisa la dirección o firma sin sello de tiempo.")


def _require_pyhanko() -> None:
    try:
        import pyhanko.sign.signers  # noqa: F401
    except ImportError as exc:  # pragma: no cover - dependency check
        raise RuntimeError("La firma digital requiere pyHanko, incluido en la instalacion completa.") from exc


# ------------------------------------------------------------------ Fields, as PyMuPDF sees them


def _reference(value: tuple[str, str]) -> int:
    return int(value[1].split()[0]) if value[0] == "xref" else 0


def _references(document: fitz.Document, xref: int, key: str) -> list[int]:
    """Objects listed in an array, whether the array is written in place or stored apart."""
    kind, value = document.xref_get_key(xref, key)
    if kind == "xref":
        value = document.xref_object(int(value.split()[0]))
    elif kind != "array":
        return []
    return [int(number) for number in re.findall(r"(\d+)\s+\d+\s+R\b", value)]


def _signature_fields(document: fitz.Document) -> list[dict[str, Any]]:
    """Every signature field: name, objects that make it up, page and whether someone signed it."""
    catalog = document.pdf_catalog()
    pages: dict[int, int] = {}
    orphans: list[tuple[int, int]] = []
    for index in range(document.page_count):
        for xref, kind, *_ in document.page_annot_xrefs(index):
            if kind == fitz.PDF_ANNOT_WIDGET:
                pages[xref] = index
                orphans.append((xref, index))

    found: list[dict[str, Any]] = []
    seen: set[int] = set()

    def walk(xref: int, prefix: str, inherited: str, signed_above: bool) -> None:
        if xref in seen:
            return
        seen.add(xref)
        name_kind, name = document.xref_get_key(xref, "T")
        full = f"{prefix}.{name}" if prefix and name_kind == "string" else name if name_kind == "string" else prefix
        own_type = document.xref_get_key(xref, "FT")
        field_type = own_type[1] if own_type[0] == "name" else inherited
        signed = signed_above or document.xref_get_key(xref, "V")[0] != "null"
        kids = _references(document, xref, "Kids")
        fields = [kid for kid in kids if document.xref_get_key(kid, "T")[0] == "string"]
        if fields:
            for kid in fields:
                walk(kid, full, field_type, signed)
            return
        seen.update(kids)
        if field_type == "/Sig":
            objects = [xref, *kids]
            page = next((pages[item] for item in objects if item in pages), None)
            found.append({"field_name": full, "objects": objects, "page_index": page, "signed": signed})

    for xref in _references(document, catalog, "AcroForm/Fields"):
        walk(xref, "", "", False)
    # Tools that copy pages often leave the stamp on the page without its form.
    for xref, _ in orphans:
        if xref in seen:
            continue
        parent = _reference(document.xref_get_key(xref, "Parent"))
        walk(xref if document.xref_get_key(xref, "FT")[0] == "name" or not parent else parent, "", "", False)
    return found


def signed_field_names(document: fitz.Document) -> list[str]:
    return [field["field_name"] for field in _signature_fields(document) if field["signed"]]


def empty_signature_fields(document: fitz.Document) -> list[dict[str, Any]]:
    return [{"field_name": field["field_name"], "page_index": field["page_index"]} for field in _signature_fields(document) if not field["signed"]]


def remove_signatures(document: fitz.Document) -> list[str]:
    """Take every signature out of a document that is about to be rewritten, with its stamp.

    Empty fields stay, so the document can still be signed. The document has to be saved with garbage
    collection, or the signature data would remain in the file as a loose object.
    """
    signed = [field for field in _signature_fields(document) if field["signed"]]
    if not signed:
        return []
    doomed = {xref for field in signed for xref in field["objects"]}
    for index in sorted({field["page_index"] for field in signed if field["page_index"] is not None} | {
        index for index in range(document.page_count) if any(item[0] in doomed for item in document.page_annot_xrefs(index))
    }):
        page = document[index]
        for widget in list(page.widgets() or []):
            if widget.xref in doomed:
                page.delete_widget(widget)

    catalog = document.pdf_catalog()
    kind, value = document.xref_get_key(catalog, "AcroForm")
    form = _reference((kind, value))
    if kind == "dict":
        # Keys of a nested dictionary cannot be replaced safely, so the form gets an object of its own.
        form = document.get_new_xref()
        document.update_object(form, value)
        document.xref_set_key(catalog, "AcroForm", f"{form} 0 R")
    holders = [(form, "Fields")] if form else []
    holders += [(parent, "Kids") for parent in {_reference(document.xref_get_key(xref, "Parent")) for xref in doomed} - doomed - {0}]
    pattern = re.compile(r"\b(?:" + "|".join(map(str, doomed)) + r")\s+\d+\s+R\b")
    for owner, key in holders:
        kind, value = document.xref_get_key(owner, key)
        if kind == "array":
            document.xref_set_key(owner, key, pattern.sub("", value))
        elif kind == "xref":
            array = int(value.split()[0])
            document.update_object(array, pattern.sub("", document.xref_object(array)))
    if form:
        document.xref_set_key(form, "SigFlags", "0")
    # Certification and long-term validation data only make sense with the signatures they refer to.
    for key in ("Perms", "DSS"):
        if document.xref_get_key(catalog, key)[0] != "null":
            document.xref_set_key(catalog, key, "null")
    return [field["field_name"] for field in signed]


def drop_page_signatures(page: Any) -> None:
    """The same for a page that pypdf is about to copy into another document."""
    from pypdf.generic import ArrayObject, NameObject

    annotations = page.get("/Annots")
    if annotations is None:
        return

    def signed(reference: Any) -> bool:
        node, field_type, value = reference.get_object(), None, None
        for _ in range(32):
            if not hasattr(node, "get"):
                break
            field_type = field_type or node.get("/FT")
            value = value if value is not None else node.get("/V")
            if node.get("/Parent") is None:
                break
            node = node["/Parent"].get_object()
        return field_type == "/Sig" and value is not None

    kept = [reference for reference in annotations.get_object() if not signed(reference)]
    if len(kept) != len(annotations.get_object()):
        page[NameObject("/Annots")] = ArrayObject(kept)


# ------------------------------------------------------------------ Review


def _common_name(certificate: Any) -> str:
    names = certificate.subject.native
    for key in ("common_name", "organization_name", "email_address"):
        value = names.get(key)
        if value:
            return str(value[0] if isinstance(value, list) else value)
    return certificate.subject.human_friendly


def _check(embedded: Any) -> dict[str, Any]:
    from pyhanko.sign.diff_analysis import ModificationLevel
    from pyhanko.sign.validation import validate_pdf_signature, validate_pdf_timestamp
    from pyhanko.sign.validation.status import SignatureCoverageLevel
    from pyhanko_certvalidator import ValidationContext

    certificate = embedded.signer_cert
    stamp_only = embedded.sig_object.get("/Type") == "/DocTimeStamp"
    details: dict[str, Any] = {"kind": "timestamp" if stamp_only else "signature", "signer": _common_name(certificate)}
    level = embedded.docmdp_level
    details["certification"] = _CERTIFICATION.get(level.value) if level else None
    # The signer's own certificate is taken as known. Without this, pyHanko would open the system store.
    context = ValidationContext(trust_roots=[certificate], other_certs=list(embedded.other_embedded_certs), allow_fetching=False)
    status = (validate_pdf_timestamp if stamp_only else validate_pdf_signature)(embedded, context)
    attested = status if stamp_only else status.timestamp_validity
    genuine_time = bool(attested and attested.intact and attested.valid)
    moment = attested.timestamp if genuine_time else embedded.self_reported_timestamp
    details["signed_at"] = moment.isoformat() if moment else None
    details["timestamped"] = genuine_time
    if not status.intact or not status.valid:
        details["status"] = BROKEN
    elif status.coverage == SignatureCoverageLevel.ENTIRE_FILE:
        details["status"] = INTACT
    elif status.coverage >= SignatureCoverageLevel.ENTIRE_REVISION and status.modification_level not in (None, ModificationLevel.OTHER) and status.docmdp_ok:
        details["status"] = EXTENDED
    else:
        details["status"] = ALTERED
    if moment:
        details["certificate_expired"] = not certificate.not_valid_before <= moment <= certificate.not_valid_after
    return details


def inspect_signatures(path: Path, password: str = "") -> list[dict[str, Any]]:
    """Who signed, when, and whether the document changed since. It never asserts legal validity."""
    with fitz.open(str(path)) as document:
        if document.needs_pass and not document.authenticate(password):
            raise PasswordNeededError("El PDF esta protegido. Introduce una contrasena valida.")
        if not document.is_pdf:
            return []
        fields = [field for field in _signature_fields(document) if field["signed"]]
    if not fields:
        return []
    _require_pyhanko()
    from pyhanko.pdf_utils.reader import PdfFileReader

    checked: dict[str, dict[str, Any]] = {}
    with path.open("rb") as source:
        try:
            reader = PdfFileReader(source, strict=False)
            if reader.encrypted:
                reader.decrypt(password)
            embedded_signatures = reader.embedded_signatures
        except Exception:  # noqa: BLE001 - a damaged file still has to list its fields
            embedded_signatures = []
        for embedded in embedded_signatures:
            details: dict[str, Any] = {"kind": "signature", "signer": None, "signed_at": None, "timestamped": False, "certification": None}
            try:
                details["signer"] = _common_name(embedded.signer_cert)
                moment = embedded.self_reported_timestamp
                details["signed_at"] = moment.isoformat() if moment else None
                details.update(_check(embedded))
            except Exception:  # noqa: BLE001 - one signature that cannot be read must not hide the others
                details["status"] = UNREADABLE
            checked[embedded.field_name] = details
    unknown = {"kind": "signature", "signer": None, "signed_at": None, "timestamped": False, "certification": None, "status": BROKEN}
    return [
        {"field_name": field["field_name"], "page_index": field["page_index"], "signed": True, **checked.get(field["field_name"], unknown)}
        for field in fields
    ]


def describe(signature: dict[str, Any]) -> str:
    moment = signature.get("signed_at")
    return f"{signature.get('signer') or signature['field_name']} ({moment[:10] if moment else 'sin fecha'})"


def removal_details(signatures: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """What a tool reports after writing a copy without the signatures of the original."""
    removed = [{key: item.get(key) for key in ("field_name", "signer", "signed_at", "status")} for item in signatures]
    if not removed:
        return {}
    names = "; ".join(describe(item) for item in removed)
    return {
        "removed_signatures": removed,
        "warnings": [f"El documento original estaba firmado y la copia cambia su contenido, así que se quitaron estas firmas, que ya no serían válidas: {names}. El original las conserva."],
    }


# ------------------------------------------------------------------ Signing


def _file_signer(settings: dict[str, Any]) -> Any:
    from pyhanko.sign import signers

    path = Path(str(settings.get("certificate_path") or ""))
    if not path.is_file():
        raise FileNotFoundError("No se encontro el certificado P12/PFX.")
    signer = signers.SimpleSigner.load_pkcs12(str(path), passphrase=str(settings.get("password", "")).encode("utf-8"))
    if signer is None:
        raise ValueError("No se pudo abrir el certificado. Comprueba el archivo y la contrasena.")
    return signer


def _windows_signer(settings: dict[str, Any]) -> Any:
    from . import windows_certificates

    return windows_certificates.load_signer(str(settings.get("certificate_id") or ""))


# Where the key comes from. Each source only has to return a pyHanko Signer, with ``close`` if it holds
# something. Identity cards and tokens are part of "windows", which lists them once their driver is installed.
SIGNER_SOURCES: dict[str, Callable[[dict[str, Any]], Any]] = {"file": _file_signer, "windows": _windows_signer}


def _require_in_force(signer: Any) -> None:
    certificate = signer.signing_cert
    now = datetime.datetime.now(datetime.timezone.utc)
    if now > certificate.not_valid_after:
        raise ValueError(f"El certificado de {_common_name(certificate)} caducó el {certificate.not_valid_after:%d/%m/%Y}. Usa uno vigente.")
    if now < certificate.not_valid_before:
        raise ValueError(f"El certificado de {_common_name(certificate)} no es válido hasta el {certificate.not_valid_before:%d/%m/%Y}.")


@contextlib.contextmanager
def open_signer(settings: dict[str, Any]) -> Iterator[Any]:
    """The signer of one or several documents. The key is released at the end, also after an error."""
    _require_pyhanko()
    source = str(settings.get("source") or "file")
    if source not in SIGNER_SOURCES:
        raise ValueError(f"Origen de certificado no compatible: {source}")
    signer = SIGNER_SOURCES[source](settings)
    try:
        _require_in_force(signer)
        yield signer
    finally:
        getattr(signer, "close", lambda: None)()


def _timestamp_client(url: str) -> Any:
    import requests
    from asn1crypto import tsp
    from pyhanko.sign import timestamps

    class Client(timestamps.HTTPTimeStamper):
        """Talks only to the address that the person typed: it does not follow redirections."""

        async def async_request_tsa_response(self, req: tsp.TimeStampReq) -> tsp.TimeStampResp:
            answer = requests.post(self.url, req.dump(), headers=self.request_headers(), timeout=self.timeout, allow_redirects=False)
            if answer.status_code != 200 or answer.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/timestamp-reply":
                raise TimestampError()
            return tsp.TimeStampResp.load(answer.content)

        async def async_timestamp(self, message_digest: bytes, md_algorithm: str) -> Any:
            try:
                return await super().async_timestamp(message_digest, md_algorithm)
            except Exception as exc:  # noqa: BLE001 - whatever the server answered, there is no timestamp
                raise TimestampError() from exc

    return Client(url, timeout=15)


def _timestamper(url: str) -> Any:
    if not re.match(r"https?://[^/\s]+", url, re.IGNORECASE):
        raise ValueError("El servidor de sello de tiempo debe empezar por https:// o http://.")
    return _timestamp_client(url)


def _stamp_text(size: tuple[float, float], lines: list[str], rotation: int) -> fitz.Document:
    """Text stamp that reads upright on a turned page. The font of each line covers any alphabet."""
    document = fitz.open()
    page = document.new_page(width=size[0], height=size[1])
    page.draw_rect(page.rect + (0.5, 0.5, -0.5, -0.5), color=(0.35, 0.4, 0.48), width=0.7)
    label, name, *rest = [html.escape(line) for line in lines]
    markup = f"<p>{label}</p><p><b>{name}</b></p>" + "".join(f"<p>{line}</p>" for line in rest)
    page.insert_htmlbox(page.rect + (5, 4, -5, -4), markup, css="p { margin: 0; font-family: sans-serif; font-size: 10pt; line-height: 1.25; }", rotate=rotation, scale_low=0)
    document.subset_fonts()
    return document


def _to_pdf_space(page: fitz.Page, rect: fitz.Rect) -> tuple[float, float, float, float]:
    """From the unrotated page as the editor shows it, measured from its crop box, to PDF coordinates."""
    box = (rect * ~page.transformation_matrix).normalize()
    return box.x0, box.y0, box.x1, box.y1


STAMP_CORNERS = ("bottom_left", "bottom_right", "top_left", "top_right")


def default_box(page: fitz.Page, corner: str = "bottom_left", taken: Iterable[fitz.Rect] = ()) -> fitz.Rect:
    """Place in a corner of the page as it is read, next to the stamps that are already there."""
    if corner not in STAMP_CORNERS:
        raise ValueError(f"Esquina no compatible: {corner}")
    width, height = min(STAMP_SIZE[0], page.rect.width), min(STAMP_SIZE[1], page.rect.height)
    left, top = min(STAMP_MARGIN, page.rect.width - width), min(STAMP_MARGIN, page.rect.height - height)
    if corner.endswith("right"):
        left = page.rect.width - width - left
    if corner.startswith("bottom"):
        top = page.rect.height - height - top
    first = box = fitz.Rect(left, top, left + width, top + height)
    occupied = [(rect * page.rotation_matrix).normalize() for rect in taken]
    step = (height + 6) * (-1 if corner.startswith("bottom") else 1)
    while any(box.intersects(rect) for rect in occupied):
        box = box + (0, step, 0, step)
        if box.y0 < 0 or box.y1 > page.rect.height:
            box = first
            break
    return (box * page.derotation_matrix).normalize()


def _chosen_page(value: Any, count: int) -> int:
    """Position of the page that the person named: the first one, the last one or its number."""
    if value in ("first", "last"):
        return 0 if value == "first" else count - 1
    number = int(value)
    if not 1 <= number <= count:
        raise ValueError(f"El documento no tiene la página {number}: tiene {count}.")
    return number - 1


def sign(input_path: Path, output_path: Path, settings: dict[str, Any], document_password: str = "", stamp: fitz.Document | None = None, signer: Any = None) -> dict[str, Any]:
    """Add one signature as an incremental update, so the ones already there are not touched.

    ``stamp`` replaces the usual text with a drawing the person placed. It has one page, already in the
    orientation of the box. ``signer`` comes from ``open_signer`` when it serves several documents. The result
    is checked before it is handed over.
    """
    if signer is None:
        with open_signer(settings) as own:
            return sign(input_path, output_path, settings, document_password, stamp, own)
    from . import windows_certificates
    from pyhanko.pdf_utils import layout
    from pyhanko.pdf_utils.content import ImportedPdfPage
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    from pyhanko.stamp import StaticStampStyle

    warnings: list[str] = []
    usage = signer.signing_cert.key_usage_value
    if (usage is not None and not usage.native & {"digital_signature", "non_repudiation"}) or windows_certificates.purpose_of(signer.signing_cert) == "authentication":
        warnings.append("key_usage")
    tsa_url = str(settings.get("tsa_url") or "").strip()
    timestamper = _timestamper(tsa_url) if tsa_url else None
    if tsa_url.lower().startswith("http://"):
        warnings.append("tsa_unencrypted")

    previous = inspect_signatures(input_path, document_password)
    certification = next((item["certification"] for item in previous if item["certification"] and item["status"] in SOUND), None)
    if certification == "no_changes":
        raise ValueError("Este documento está certificado y no admite ningún cambio, ni siquiera otra firma.")

    visible = bool(settings.get("visible", True))
    with fitz.open(str(input_path)) as document:
        if document.needs_pass:
            document.authenticate(document_password)
        existing = {field["field_name"]: field for field in _signature_fields(document)}
        name = str(settings.get("field_name") or "")
        if not name:
            name, number = DEFAULT_FIELD_NAME, 2
            while name in existing:
                name, number = f"{DEFAULT_FIELD_NAME}{number}", number + 1
        field = existing.get(name)
        if field and field["signed"]:
            raise ValueError(f"El campo «{name}» ya está firmado.")
        if field:
            page_index = field["page_index"]
        elif visible and settings.get("stamp_page"):
            page_index = _chosen_page(settings["stamp_page"], document.page_count)
        else:
            page_index = min(max(0, int(settings.get("page_index") or 0)), document.page_count - 1)
        page = document[page_index] if page_index is not None else None
        rect = None
        if field and page is not None:
            # An empty field already has its place. A field without area was meant to be invisible.
            rect = next((widget.rect for widget in page.widgets() or [] if widget.xref in field["objects"]), None)
            visible = rect is not None and rect.width > 1 and rect.height > 1
        elif visible and page is not None:
            if certification:
                raise ValueError("Este documento está certificado y no admite una firma visible nueva. Desactiva «Firma visible» o firma en un campo vacío que ya tenga.")
            box = settings.get("box")
            stamps = {xref for item in existing.values() for xref in item["objects"]}
            rect = default_box(page, str(settings.get("stamp_corner") or "bottom_left"), [widget.rect for widget in page.widgets() or [] if widget.xref in stamps])
            if box:
                rect = fitz.Rect(float(box["x"]), float(box["y"]), float(box["x"]) + max(1.0, float(box["width"])), float(box["y"]) + max(1.0, float(box["height"])))
        if visible:
            position = _to_pdf_space(page, rect)
            rotation = page.rotation

    metadata = signers.PdfSignatureMetadata(
        field_name=name,
        reason=str(settings.get("reason") or "") or None,
        location=str(settings.get("location") or "") or None,
        subfilter=fields.SigSeedSubFilter.PADES,
    )
    try:
        with tempfile.TemporaryDirectory(prefix="everend-stamp-") as workspace, input_path.open("rb") as source:
            style = StaticStampStyle(border_width=0, background_opacity=0)
            if visible:
                if stamp is None:
                    moment = datetime.datetime.now().astimezone()
                    lines = [str(settings.get("stamp_label") or DEFAULT_STAMP_LABEL), _common_name(signer.signing_cert), f"{moment:%Y-%m-%d %H:%M:%S %z}"]
                    drawing = _stamp_text((rect.width, rect.height), lines, rotation)
                else:
                    drawing = stamp
                stamp_path = Path(workspace) / "stamp.pdf"
                # pyHanko copies a plain page more reliably than one packed in object streams.
                drawing.save(str(stamp_path), garbage=4, deflate=True)
                if stamp is None:
                    drawing.close()
                style = StaticStampStyle(
                    border_width=0, background=ImportedPdfPage(str(stamp_path)), background_opacity=1,
                    background_layout=layout.SimpleBoxLayoutRule(
                        x_align=layout.AxisAlignment.ALIGN_MID, y_align=layout.AxisAlignment.ALIGN_MID,
                        inner_content_scaling=layout.InnerScaling.STRETCH_FILL,
                    ),
                )
            writer = IncrementalPdfFileWriter(source, strict=False)
            if writer.prev.encrypted:
                writer.encrypt(document_password)
            if visible and not field:
                fields.append_signature_field(writer, fields.SigFieldSpec(sig_field_name=name, on_page=page_index, box=position))
            with output_path.open("wb") as target:
                signers.PdfSigner(metadata, signer=signer, timestamper=timestamper, stamp_style=style).sign_pdf(writer, output=target)
        _verify(output_path, document_password, name, previous, bool(timestamper))
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    return {
        "field_name": name,
        "signer": _common_name(signer.signing_cert),
        "profile": "PAdES-B-T" if timestamper else "PAdES-B-B",
        "timestamped": bool(timestamper),
        "validation": "cryptographically-valid",
        # Trust depends on lists of authorities that this check does not consult.
        "trusted": None,
        "warnings": warnings,
    }


def _verify(path: Path, password: str, field_name: str, previous: list[dict[str, Any]], timestamped: bool) -> None:
    after = {item["field_name"]: item for item in inspect_signatures(path, password)}
    if after.get(field_name, {}).get("status") != INTACT:
        raise RuntimeError("No se pudo validar la firma generada.")
    if timestamped and not after[field_name]["timestamped"]:
        raise TimestampError()
    damaged = worsened(previous, after.values())
    if damaged:
        raise RuntimeError(f"La firma nueva invalidaría las anteriores y no se guardó: {'; '.join(map(describe, damaged))}.")


def worsened(before: Iterable[dict[str, Any]], after: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Signatures that were sound and no longer are."""
    states = {item["field_name"]: item["status"] for item in after}
    return [item for item in before if item["status"] in SOUND and states.get(item["field_name"]) not in SOUND]


def encrypt_for_signing(source: io.BytesIO, output_path: Path, encryption: dict[str, Any]) -> None:
    """PyMuPDF stores the encryption settings in a way that pyHanko cannot extend with a signature."""
    _require_pyhanko()
    from pyhanko.pdf_utils.crypt.permissions import StandardPermissions
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.pdf_utils.writer import copy_into_new_writer

    writer = copy_into_new_writer(PdfFileReader(source))
    # Both libraries use the permission bits of the PDF standard.
    permissions = StandardPermissions(encryption["permissions"]) | StandardPermissions.TOLERATE_MISSING_PDF_MAC
    writer.encrypt(encryption["owner_pw"], encryption["user_pw"], perms=permissions, pdf_mac=False)
    with output_path.open("wb") as target:
        writer.write(target)


# ------------------------------------------------------------------ Filling a signed form


def write_form_values(source: Path, filled: Path, output: Path, names: set[str], password: str = "") -> None:
    """Add the values of some fields to a signed PDF without rewriting it.

    ``filled`` is a copy of ``source`` that PyMuPDF saved incrementally. It also touches borders and fonts,
    which a signature does not allow, so only the value and its appearance are taken from there.
    """
    _require_pyhanko()
    from pyhanko.pdf_utils import generic
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.pdf_utils.reader import PdfFileReader

    with fitz.open(str(filled)) as document:
        if document.needs_pass:
            document.authenticate(password)
        widgets = {widget.xref for page in document for widget in page.widgets() or [] if widget.field_name in names}
        owners = {xref: _reference(document.xref_get_key(xref, "Parent")) if document.xref_get_key(xref, "T")[0] == "null" else xref for xref in widgets}
    with source.open("rb") as original, filled.open("rb") as copy:
        writer = IncrementalPdfFileWriter(original, strict=False)
        reader = PdfFileReader(copy, strict=False)
        if writer.prev.encrypted:
            writer.encrypt(password)
            reader.decrypt(password)

        def transfer(xref: int, keys: tuple[str, ...]) -> None:
            new = reader.get_object(generic.Reference(xref, 0, reader))
            target = writer.get_object(generic.Reference(xref, 0, writer))
            for key in keys:
                if key in new:
                    target[generic.NameObject(key)] = writer.import_object(new.raw_get(key))
                elif key in target:
                    del target[key]
            writer.mark_update(generic.Reference(xref, 0, writer))

        for xref, owner in owners.items():
            button = reader.get_object(generic.Reference(owner or xref, 0, reader)).get("/FT") == "/Btn"
            # Every state of a check box is already drawn; only the chosen one changes.
            transfer(xref, ("/AS",) if button else ("/AP",))
        for owner in set(owners.values()) - {0}:
            transfer(owner, ("/V",))
        with output.open("wb") as target:
            writer.write(target)
