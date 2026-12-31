"""Reconoce qué es un documento, su fecha, su número y quién lo emitió, a partir de su texto o con OCR.

Son reglas sobre lo que se lee en las primeras páginas: aciertan con documentos habituales, sobre todo
peruanos, y cada dato lleva su grado de certeza. Un dato dudoso se muestra, pero no se usa para el nombre.
"""

from __future__ import annotations

import re
import tempfile
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import fitz

from .ocr_engine import OcrSession, OcrUnavailable, OcrWord
from .pdf_processor import PDFProcessor
from .pdf_tools import PDFTools


PAGES = 3
_SERIES = re.compile(r"(?<![A-Za-z0-9])([FBE])([0-9OQIl]{3})(?= ?[-–] ?\d)")
_DIGITS = str.maketrans("OQIl", "0011")
HIGH, MEDIUM, LOW = "high", "medium", "low"


@dataclass(frozen=True)
class Segment:
    """Un trozo de texto seguido, con su lugar en la página."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page: int = 0

    @property
    def height(self) -> float:
        return max(1.0, self.y1 - self.y0)

    @property
    def key(self) -> str:
        return fold(self.text)


@dataclass(frozen=True)
class Fact:
    value: str
    confidence: str


@dataclass
class Facts:
    kind: str = "other"  # invoice, receipt, contract, certificate, statement, letter, other
    type: Optional[Fact] = None  # Como se llama el documento: «Factura», «Recibo por honorarios», «Invoice»…
    date: Optional[Fact] = None  # AAAA-MM-DD, que ordena los archivos por sí solo.
    number: Optional[Fact] = None
    issuer: Optional[Fact] = None
    ruc: Optional[Fact] = None
    source: str = "text"  # text, ocr, none
    notes: list[str] = field(default_factory=list)

    def reliable(self, name: str) -> str:
        fact = getattr(self, name)
        return fact.value if fact and fact.confidence != LOW else ""


def fold(text: str) -> str:
    """Mayúsculas sin acentos, para comparar con las reglas."""
    decomposed = unicodedata.normalize("NFKD", text.replace("º", "°"))
    return " ".join("".join(character for character in decomposed if not unicodedata.combining(character)).upper().split())


# ------------------------------------------------------------------- Lectura
class OcrReader:
    """Abre el reconocimiento de texto solo si hace falta y lo comparte entre varios documentos."""

    def __init__(self, language: str = "auto", factory: Callable[[str], OcrSession] = OcrSession) -> None:
        self.language = language
        self.factory = factory
        self.session: Optional[OcrSession] = None

    def __enter__(self) -> "OcrReader":
        return self

    def __exit__(self, *_: object) -> None:
        if self.session is not None:
            self.session.close()

    def read(self, page: fitz.Page) -> list[Segment]:
        if self.session is None:
            self.session = self.factory(self.language)
        zoom = min(300 / 72, (self.session.max_dimension - 2) / max(page.rect.width, page.rect.height))
        with tempfile.TemporaryDirectory(prefix="everend-facts-") as workspace:
            image = Path(workspace) / "pagina.png"
            page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False).save(image)
            return _join_words(self.session.recognize(image), zoom, page.number)


def _join_words(words: Iterable[OcrWord], zoom: float, page: int) -> list[Segment]:
    result: list[Segment] = []
    line = None
    for word in words:
        x0, y0, x1, y1 = word.x / zoom, word.y / zoom, (word.x + word.width) / zoom, (word.y + word.height) / zoom
        last = result[-1] if result and word.line == line else None
        if last and -2 < x0 - last.x1 < 1.8 * last.height:
            result[-1] = Segment(f"{last.text} {word.text}", last.x0, min(last.y0, y0), x1, max(last.y1, y1), page)
        else:
            result.append(Segment(word.text, x0, y0, x1, y1, page))
        line = word.line
    return result


def _page_segments(page: fitz.Page) -> list[Segment]:
    result = []
    for block in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
        for line in block.get("lines", []):
            # Arial y otras fuentes comparten el dibujo del guion con el guion opcional, que es el que se extrae.
            text = " ".join("".join(span["text"] for span in line["spans"]).replace("\u00ad", "-").split())
            if text and abs(line["dir"][1]) < 0.1:
                result.append(Segment(text, *line["bbox"], page.number))
    return result


def read_facts(path: Path, ocr: OcrReader, token: Any = None) -> Facts:
    """No falla con un documento protegido o sin texto: lo cuenta en ``notes``. Sí con uno dañado."""
    try:
        document = PDFProcessor._open(path)
    except PermissionError:
        return Facts(source="none", notes=["protected"])
    segments: list[Segment] = []
    source, notes = "text", []
    with document:
        for page in document.pages(0, min(PAGES, document.page_count)):
            if token:
                token.raise_if_cancelled()
            if not PDFTools.needs_ocr(page):
                segments.extend(_page_segments(page))
                continue
            if page.number > 1 or "ocr_unavailable" in notes:
                continue
            try:
                found = ocr.read(page)
            except OcrUnavailable:
                notes.append("ocr_unavailable")
                continue
            if found:
                source = "ocr"
            # Las series electrónicas, como F001, se leen a menudo «FOOI».
            segments.extend(replace(item, text=_SERIES.sub(lambda match: match[1] + match[2].translate(_DIGITS), item.text)) for item in found)
    if not segments:
        return Facts(source="none", notes=notes or ["no_text"])
    facts = find_facts(segments)
    facts.source = source
    facts.notes.extend(notes)
    if source == "ocr":
        # El OCR confunde cifras y letras parecidas, y un número equivocado no se nota a simple vista.
        for name in ("number", "issuer", "ruc", "date"):
            fact = getattr(facts, name)
            if fact and fact.confidence == HIGH and name != "ruc":
                setattr(facts, name, Fact(fact.value, MEDIUM))
    return facts


# ---------------------------------------------------------------- Vecindario
def _rows(segments: list[Segment]) -> list[list[Segment]]:
    rows: list[list[Segment]] = []
    for item in sorted(segments, key=lambda item: (item.page, (item.y0 + item.y1) / 2, item.x0)):
        last = rows[-1][-1] if rows else None
        if last and last.page == item.page and abs((last.y0 + last.y1) - (item.y0 + item.y1)) / 2 < 0.45 * min(last.height, item.height):
            rows[-1].append(item)
        else:
            rows.append([item])
    return [sorted(row, key=lambda item: item.x0) for row in rows]


def _beside(label: Segment, segments: list[Segment], far: float = 260) -> list[Segment]:
    """Lo que hay a la derecha de una etiqueta y, después, lo que tiene justo debajo."""
    middle = (label.y0 + label.y1) / 2
    right = [item for item in segments if item is not label and item.page == label.page and item.y0 < middle < item.y1 and -2 < item.x0 - label.x1 < far]
    below = [item for item in segments if item is not label and item.page == label.page and 0 < (item.y0 + item.y1) / 2 - middle < 2.6 * label.height and item.x0 < label.x1 + 10 and item.x1 > label.x0 - 10]
    return sorted(right, key=lambda item: item.x0) + sorted(below, key=lambda item: item.y0)


# ---------------------------------------------------------------------- Tipo
# (clase, nombre, título). El orden importa: las más concretas van primero.
_TITLES: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple((kind, label, re.compile(rf"(?:{pattern})\b(?P<rest>.*)$")) for kind, label, pattern in (
    ("other", "Nota de crédito", r"NOTA DE CREDITO"), ("other", "Nota de débito", r"NOTA DE DEBITO"), ("other", "Credit note", r"CREDIT (?:NOTE|MEMO)"),
    ("other", "Guía de remisión", r"GUIA DE REMISION"), ("other", "Boleta de pago", r"BOLETA DE (?:PAGO|REMUNERACIONES)"), ("other", "Orden de compra", r"ORDEN DE COMPRA"),
    ("other", "Purchase order", r"PURCHASE ORDER"), ("other", "Cotización", r"COTIZACION|PROFORMA(?! INVOICE)|PRESUPUESTO"), ("other", "Quote", r"QUOT(?:E|ATION)"),
    ("receipt", "Recibo por honorarios", r"RECIBO POR HONORARIOS"), ("receipt", "Boleta", r"BOLETA(?: DE VENTA)?"),
    ("receipt", "Comprobante", r"(?:CONSTANCIA|COMPROBANTE|VOUCHER) DE (?:PAGO|TRANSFERENCIA|DEPOSITO|OPERACION)|VOUCHER"),
    ("invoice", "Factura", r"FACTURA"), ("invoice", "Invoice", r"(?:TAX |COMMERCIAL |SALES |PROFORMA )?INVOICE"),
    ("receipt", "Recibo", r"RECIBO"), ("receipt", "Receipt", r"(?:PAYMENT |SALES |OFFICIAL )?RECEIPT"),
    ("statement", "Estado de cuenta", r"(?:ESTADO|EXTRACTO|RESUMEN) DE CUENTA|EXTRACTO BANCARIO"), ("statement", "Statement", r"(?:BANK |ACCOUNT |CREDIT CARD |MONTHLY )?STATEMENT(?: OF ACCOUNT)?"),
    ("contract", "Adenda", r"ADENDA"), ("contract", "Contrato", r"CONTRATO"), ("contract", "Convenio", r"CONVENIO"),
    ("contract", "Agreement", r"(?:[A-Z-]+ ){0,4}AGREEMENT"), ("contract", "Contract", r"(?:[A-Z-]+ ){0,3}CONTRACT"),
    ("certificate", "Constancia", r"CONSTANCIA"), ("certificate", "Certificado", r"CERTIFICADO"), ("certificate", "Diploma", r"DIPLOMA"), ("certificate", "Certificate", r"CERTIFICATE"),
    ("letter", "Carta", r"CARTA"), ("letter", "Letter", r"(?:COVER |OFFER )?LETTER"),
))
_CUES: dict[str, tuple[str, str, str]] = {
    "invoice": ("Factura", "Invoice", r"\bI\.?G\.?V\b|\bI\.?V\.?A\b|SUB ?TOTAL|OP\. ?GRAVADA|BILL(?:ED)? TO|AMOUNT DUE|FORMA DE PAGO"),
    "statement": ("Estado de cuenta", "Statement", r"SALDO (?:ANTERIOR|INICIAL|FINAL|DISPONIBLE)|CARGOS|ABONOS|(?:OPENING|CLOSING|PREVIOUS) BALANCE|WITHDRAWALS"),
    "contract": ("Contrato", "Agreement", r"CLAUSULA|CONSTE POR EL PRESENTE|DE UNA PARTE|DE LA OTRA PARTE|LAS PARTES|THE PARTIES|HEREINAFTER|IN WITNESS WHEREOF"),
    "certificate": ("Constancia", "Certificate", r"SE OTORGA|HACE CONSTAR|CERTIFICA QUE|DEJA(?:R)? CONSTANCIA|THIS IS TO CERTIFY|HAS SUCCESSFULLY COMPLETED|IS AWARDED"),
    "letter": ("Carta", "Letter", r"DE (?:MI|NUESTRA) CONSIDERACION|^ESTIMAD[OA]S?\b|ATENTAMENTE|CORDIALMENTE|^DEAR\b|SINCERELY|YOURS (?:FAITHFULLY|TRULY)|^PRESENTE ?[.-]"),
}
_ENGLISH = re.compile(r"\b(THE|AND|OF|FOR|THIS|DATE|TOTAL DUE|WITH|YOUR)\b")
_SPANISH = re.compile(r"\b(EL|LA|DE|DEL|LOS|LAS|PARA|FECHA|CON|POR|QUE)\b")


def _is_english(segments: list[Segment]) -> bool:
    text = " ".join(item.key for item in segments)
    return len(_ENGLISH.findall(text)) > len(_SPANISH.findall(text))


def _find_type(segments: list[Segment], electronic: Optional[str]) -> tuple[str, Optional[Fact], Optional[Segment]]:
    scores: dict[str, float] = {}
    names: dict[str, tuple[float, str, Optional[Segment]]] = {}
    first = [item for item in segments if item.page == segments[0].page]
    bottom = max(item.y1 for item in first)
    top = min(item.y0 for item in first)
    usual = sorted(item.height for item in first)[len(first) // 2]
    for item in first:
        text = re.sub(r"^[^A-Z]+", "", item.key)
        for kind, label, pattern in _TITLES:
            match = pattern.match(text)
            if not match:
                continue
            rest = match["rest"].strip(" .:-")
            # «Factura N° 5» es un título; «Contrato que celebran…» o «Fecha del contrato», una frase.
            if len(text) > 80 or re.match(r"(?:ANTERIOR|QUE|SE|ES|HA|SERA|DEBE|IS|WAS|SHALL|WILL|HAS|DATE|DUE)\b", rest):
                continue
            large, high = item.height > 1.25 * usual, item.y0 < top + 0.4 * (bottom - top)
            value = 6.0 if (large or high) and len(rest) <= 45 else 4.0 if large or high or len(rest) < 4 else 1.0
            if value > names.get(kind, (0, "", None))[0]:
                names[kind] = (value, label, item)
            break
    for kind, (value, _, _) in names.items():
        scores[kind] = value
    english = _is_english(segments)
    for kind, (spanish_name, english_name, pattern) in _CUES.items():
        found = {match[0] for item in segments for match in re.finditer(pattern, item.key)}
        if found:
            scores[kind] = scores.get(kind, 0) + min(4, 1.5 * len(found))
            names.setdefault(kind, (0, english_name if english else spanish_name, None))
    if electronic:
        kind, label = {"F": ("invoice", "Factura"), "B": ("receipt", "Boleta")}.get(electronic[0], ("", ""))
        if kind:
            scores[kind] = scores.get(kind, 0) + 2
            names.setdefault(kind, (0, label, None))
    if not scores:
        return "other", None, None
    ranking = sorted(scores, key=lambda kind: -scores[kind])
    best = ranking[0]
    margin = scores[best] - (scores[ranking[1]] if len(ranking) > 1 else 0)
    confidence = HIGH if scores[best] >= 6 and margin >= 2 else MEDIUM if scores[best] >= 4 and margin >= 1 else LOW
    return best, Fact(names[best][1], confidence), names[best][2]


# --------------------------------------------------------------------- Fecha
_MONTHS = {name[:3]: number for names in (
    "ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE", "JANUARY FEBRUARY MARCH APRIL MAY JUNE JULY AUGUST SEPTEMBER OCTOBER NOVEMBER DECEMBER",
) for number, name in enumerate(names.split(), start=1)} | {"SET": 9}
_MONTH = r"(ENE(?:RO)?|FEB(?:RERO|RUARY)?|MAR(?:ZO|CH)?|ABR(?:IL)?|APR(?:IL)?|MAYO?|JUN(?:IO|E)?|JUL(?:IO|Y)?|AGO(?:STO)?|AUG(?:UST)?|SE[PT]T?(?:IEMBRE|EMBER)?|OCT(?:UBRE|OBER)?|NOV(?:IEMBRE|EMBER)?|DIC(?:IEMBRE)?|DEC(?:EMBER)?|JAN(?:UARY)?)"
_NUMERIC = re.compile(r"(?<![\d./-])(\d{1,2}) ?([/.-]) ?(\d{1,2}) ?\2 ?(\d{4}|\d{2})(?![\d/-])")
_ISO = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_WRITTEN = re.compile(rf"(?<!\d)(\d{{1,2}})(?:°|ER|ST|ND|RD|TH)? ?(?:DE |DIAS DEL MES DE |-|/|\.)? ?{_MONTH}\.?,? ?(?:DEL? (?:ANO )?|-|/)? ?(\d{{4}})(?!\d)")
_AMERICAN = re.compile(rf"\b{_MONTH}\.? (\d{{1,2}})(?:ST|ND|RD|TH)?,? (\d{{4}})(?!\d)")
_ISSUED = re.compile(r"(?:FECHA|F\.) ?(?:DE )?(?:EMISION|FACTURA|EXPEDICION|OPERACION)|EMITIDO|(?:ISSUE|INVOICE|STATEMENT|RECEIPT) DATE|DATE (?:OF ISSUE|ISSUED|PAID)|ISSUED ON")
_PLAIN = re.compile(r"^(?:FECHA|DATE)\b ?:?")
_OTHER_DATE = re.compile(r"VENC|NACIM|\bDUE\b|BIRTH|IMPRE|PRINT|INICIO|INGRESO|VIGEN|PAGO|EXPIR|VALID|ENTREGA|INSCRI|TRASLADO|\bFIN\b|START|\bEND\b|REFEREN|MODIFICA|RESOLUCION|\bLEY\b|DECRETO|HASTA|DESDE")
_PERIOD = re.compile(r"PERIODO|PERIOD|CORTE|CLOSING DATE|DEL .* AL ")


def _date_text(year: int, month: int, day: int) -> Optional[str]:
    try:
        found = date(year, month, day)
    except ValueError:
        return None
    return found.isoformat() if 1950 <= year <= date.today().year + 1 else None


def _dates_in(text: str, american: Optional[bool]) -> list[tuple[str, bool]]:
    """Fechas de un texto y si se pueden leer de una sola manera."""
    found: list[tuple[int, Optional[str], bool]] = []
    for match in _ISO.finditer(text):
        found.append((match.start(), _date_text(int(match[1]), int(match[2]), int(match[3])), True))
    for match in _WRITTEN.finditer(text):
        found.append((match.start(), _date_text(int(match[3]), _MONTHS[match[2][:3]], int(match[1])), True))
    for match in _AMERICAN.finditer(text):
        found.append((match.start(), _date_text(int(match[3]), _MONTHS[match[1][:3]], int(match[2])), True))
    for match in _NUMERIC.finditer(text):
        first, second, year = int(match[1]), int(match[3]), int(match[4])
        year += 0 if year > 99 else 2000 if year <= date.today().year % 100 + 1 else 1900
        swapped = second > 12 or bool(american) and first <= 12
        value = _date_text(year, first, second) if swapped else _date_text(year, second, first)
        found.append((match.start(), value, american is not None or first == second or first > 12 or second > 12))
    return [(value, sure) for _, value, sure in sorted(found, key=lambda item: item[0]) if value]


def _find_date(segments: list[Segment], rows: list[list[Segment]], kind: str) -> tuple[Optional[Fact], bool]:
    """La fecha de emisión y si hubo una que se puede leer de dos maneras."""
    english = _is_english(segments)
    american: Optional[bool] = None
    if english:
        # 03/04/2024 es marzo o abril según el país; otra fecha del documento puede aclararlo.
        for match in (found for item in segments for found in _NUMERIC.finditer(item.key)):
            if int(match[3]) > 12:
                american = True
            elif int(match[1]) > 12:
                american = False
    else:
        american = False
    candidates: list[tuple[int, str, bool]] = []
    for row in rows:
        text = "  ".join(item.key for item in row)
        if kind == "statement" and _PERIOD.search(text):
            candidates.extend((9, value, sure) for value, sure in _dates_in(text, american)[-1:])
        for item in row:
            own = _dates_in(item.key, american)
            issued, plain_label, other = _ISSUED.search(item.key), _PLAIN.match(item.key), _OTHER_DATE.search(item.key)
            if (issued or plain_label and not other) and not own:
                near = next((found for other_item in _beside(item, segments) if (found := _dates_in(other_item.key, american)) and not _OTHER_DATE.search(other_item.key)), [])
                candidates.extend((10 if issued else 8, value, sure) for value, sure in near[:1])
                continue
            for value, sure in own[:2]:
                if issued:
                    candidates.append((10, value, sure))
                elif other:
                    candidates.append((0, value, sure))
                elif plain_label:
                    candidates.append((8, value, sure))
                elif re.match(r"^[A-Z .]{3,40}, ?(?:EL )?(?:\d|[A-Z]+ \d)", item.key) or "DIAS DEL MES" in item.key:
                    candidates.append((8 if kind in {"letter", "contract", "certificate"} else 6, value, sure))
                elif len(item.key) <= 24 and kind == "letter":
                    candidates.append((7, value, sure))
                else:
                    before = row[row.index(item) - 1].key if row.index(item) else ""
                    candidates.append((0 if _OTHER_DATE.search(before) else 3, value, sure))
    candidates = [entry for entry in candidates if entry[0]]
    if not candidates:
        return None, False
    score, value, sure = max(candidates, key=lambda entry: entry[0])
    alone = len({entry[1] for entry in candidates}) == 1
    confidence = HIGH if score >= 8 else MEDIUM if score >= 6 or alone else LOW
    return Fact(value, confidence if sure else LOW), not sure


# -------------------------------------------------------------------- Número
_ELECTRONIC = re.compile(r"(?<![A-Z0-9])([FBE][A-Z0-9]{2}[0-9]) ?[-–] ?(?:N?[°O]?\.? ?)?(\d{1,8})(?![\d-])")
_PRINTED = re.compile(r"(?<![\d-])(\d{3,4}) ?[-–] ?(?:N°\.? ?)?(\d{4,8})(?![\d-])")
_NUMBER_SIGN = r"(?:N ?°|NRO|NUMERO|NUMBER|NO|NUM|#)"
_LABELLED = re.compile(rf"\b(?:FACTURA|BOLETA|RECIBO|CONTRATO|CONVENIO|CONSTANCIA|CERTIFICADO|CARTA|COMPROBANTE|INVOICE|RECEIPT|CONTRACT|AGREEMENT|CERTIFICATE|OPERACION|NOTA DE CREDITO|ORDEN DE COMPRA|COTIZACION|PURCHASE ORDER|QUOTE)(?: [A-Z]+){{0,2}} ?(?:{_NUMBER_SIGN}\.? ?:?|:) ?(.*)$")
_CODE = re.compile(r"^([A-Z0-9][A-Z0-9/._-]{0,24})")
_REFERENCE = re.compile(r"MODIFICA|REFEREN|RELACIONAD|GUIA|ANTERIOR|\bO/?C\b|PEDIDO")


def _find_number(segments: list[Segment], title: Optional[Segment]) -> Optional[Fact]:
    electronic = []
    for item in segments:
        for match in _ELECTRONIC.finditer(item.key):
            value = f"{match[1]}-{match[2]}"
            if not _REFERENCE.search(item.key) and value not in electronic:
                electronic.append(value)
    if electronic:
        return Fact(electronic[0], HIGH if len(electronic) == 1 or title is not None else MEDIUM)
    near = ([title, *_beside(title, segments)] if title else []) + [item for item in segments if item is not title]
    for item in near:
        match = _LABELLED.search(item.key)
        if not match or _REFERENCE.search(item.key):
            continue
        rest = match[1].strip()
        options = [rest] if rest else [other.key for other in _beside(item, segments)[:2]]
        for option in options:
            code = _CODE.match(re.sub(rf"^{_NUMBER_SIGN}\.? ?:? ?", "", option))
            value = code[1].strip("._-/") if code else ""
            if any(character.isdigit() for character in value) and not _dates_in(option, False):
                return Fact(value, HIGH)
    if title:
        for item in [title, *_beside(title, segments)]:
            printed = _PRINTED.search(item.key)
            signed = re.search(rf"(?:^|\s){_NUMBER_SIGN}\.? ?:? ?([A-Z0-9][A-Z0-9/._-]*\d[A-Z0-9/._-]*)", item.key)
            if printed or signed and not re.search(r"R\.?U\.?C|DNI|TELEF|CUENTA", item.key):
                return Fact(f"{printed[1]}-{printed[2]}" if printed else signed[1].strip("._-/"), MEDIUM)
    return None


# -------------------------------------------------------------------- Emisor
_RUC = re.compile(r"(?<!\d)((?:10|15|16|17|20)\d{9})(?!\d)")
_COMPANY = re.compile(r"^(.{2,80}?[ ,.](?:S\.? ?A\.? ?C\.?|S\.? ?A\.? ?A?\.?|E\.? ?I\.? ?R\.? ?L\.?|S\.? ?R\.? ?L\.?(?: ?TDA\.?)?|S\.? ?C\.? ?R\.? ?L\.?|LTDA\.?|S\.? ?L\.? ?U?\.?|INC\.?|L\.? ?L\.? ?C\.?|LTD\.?|LIMITED|CORP\.?|CORPORATION|GMBH|PLC))(?=$|[ ,;-])")
_INSTITUTION = re.compile(r"^(?:UNIVERSIDAD|INSTITUTO|COLEGIO|MUNICIPALIDAD|MINISTERIO|GOBIERNO REGIONAL|BANCO|CAJA|FUNDACION|ASOCIACION|CLINICA|HOSPITAL|COOPERATIVA|NOTARIA|CENTRO|ESCUELA|ACADEMIA|SUPERINTENDENCIA|UNIVERSITY|INSTITUTE|BANK|[A-Z]+ (?:UNIVERSITY|BANK|COLLEGE|INSTITUTE|FOUNDATION))\b")
_BANKS = (("BANCO DE CREDITO", "BCP"), ("VIABCP", "BCP"), ("BBVA", "BBVA"), ("INTERBANK", "Interbank"), ("SCOTIABANK", "Scotiabank"), ("BANCO DE LA NACION", "Banco de la Nación"),
          ("BANBIF", "BanBif"), ("MIBANCO", "Mibanco"), ("BANCO PICHINCHA", "Banco Pichincha"), ("BANCO FALABELLA", "Banco Falabella"), ("BANCO RIPLEY", "Banco Ripley"))
_CUSTOMER = re.compile(r"^(?:SENOR(?:\(ES\)|ES|A)?\b|SR\.|SRES\b|CLIENTE|ADQUI[RE]+NTE|USUARIO|DATOS DEL CLIENTE|FACTURAR A|RECIBI(?:MOS)? DE|BILL(?:ED)? TO|SOLD TO|SHIP TO|CUSTOMER|CLIENT\b|RECEIVED FROM|TITULAR|DESTINATARIO|TO:)")


def valid_ruc(text: str) -> bool:
    """La última cifra del RUC se calcula con las otras diez."""
    if not _RUC.fullmatch(text):
        return False
    rest = 11 - sum(int(digit) * weight for digit, weight in zip(text, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return int(text[10]) == rest % 10


def _customer_area(segments: list[Segment]) -> set[int]:
    """Lo que está junto a «Señor(es)» o «Bill to» describe a quien recibe el documento."""
    area: set[int] = set()
    for label in segments:
        if not _CUSTOMER.match(label.key):
            continue
        area.add(id(label))
        for item in segments:
            if item.page != label.page:
                continue
            down = item.y0 - label.y0
            if -0.5 * label.height < down < 5.5 * label.height and (abs(item.x0 - label.x0) < 60 or label.x1 - 5 <= item.x0 < label.x1 + 130):
                area.add(id(item))
    return area


def _find_issuer(segments: list[Segment], title: Optional[Segment], kind: str) -> tuple[Optional[Fact], Optional[Fact]]:
    customer = _customer_area(segments)
    others = [item for item in segments if id(item) not in customer]
    taxes = [(match[1], item) for item in others for match in _RUC.finditer(item.key) if valid_ruc(match[1])]
    ruc: Optional[Fact] = None
    place: Optional[Segment] = None
    if taxes:
        if title:
            taxes.sort(key=lambda entry: (entry[1].page != title.page, abs(entry[1].y0 - title.y0) + 0.2 * abs(entry[1].x0 - title.x0)))
        value, place = taxes[0]
        ruc = Fact(value, HIGH if len({entry[0] for entry in taxes}) == 1 or title and abs(place.y0 - title.y0) < 90 else MEDIUM)

    if kind == "statement":
        for item in others:
            bank = next((name for key, name in _BANKS if key in item.key), None)
            if bank:
                return Fact(bank, HIGH), ruc
    if kind == "contract":
        text = " ".join(item.text for item in segments)
        party = re.search(r"de una parte,?\s+(?:la empresa\s+)?([^,;]{3,90}?)(?=,|;|\s+con\s+R\.?U\.?C|\s+identificad)", text, re.IGNORECASE)
        if party:
            return Fact(_tidy(party[1]), MEDIUM), ruc

    companies: list[tuple[float, str, bool]] = []
    first = segments[0].page
    for item in others:
        key = re.sub(r"^(?:RAZON SOCIAL|EMPRESA|EMISOR|PROVEEDOR|FROM|SELLER|VENDOR) ?:? ?", "", item.key)
        offset = len(item.key) - len(key)
        company = _COMPANY.match(key)
        if company and not re.search(r"\b(?:QUE|IDENTIFICADO|MEDIANTE|ENTRE)\b", company[1]):
            distance = abs(item.y0 - place.y0) if place and place.page == item.page else item.y0 + 1000 * (item.page - first)
            companies.append((distance, _original(item.text, offset, len(company[1])), True))
        elif _INSTITUTION.match(key) and len(key) <= 80 and item.page == first and len(key.split()) > 1:
            companies.append((item.y0 + 40, _original(item.text, offset, len(key)), False))
    if companies:
        distance, name, legal = min(companies, key=lambda entry: entry[0])
        return Fact(_tidy(name), HIGH if legal and place is not None and distance < 110 else MEDIUM), ruc
    if ruc and ruc.value.startswith("10") and place:
        # En un recibo por honorarios emite una persona, y su nombre está junto a su RUC.
        for item in sorted(others, key=lambda item: abs(item.y0 - place.y0)):
            if item.page == place.page and abs(item.y0 - place.y0) < 60 and item is not title and re.fullmatch(r"[A-Z]+(?:[ ,]+[A-Z]+){1,6}", item.key) and not any(pattern.match(item.key) for _, _, pattern in _TITLES):
                return Fact(_tidy(item.text), MEDIUM), ruc
    return None, ruc


def _original(text: str, offset: int, length: int) -> str:
    """El trozo tal como se escribió. Sin acentos cambia poco la longitud, pero puede cambiar."""
    text = " ".join(text.split())
    return text[offset:offset + length] if len(fold(text)) == len(text) else fold(text)[offset:offset + length]


def _tidy(name: str) -> str:
    return " ".join(name.split()).strip(" ,;:-")[:70]


def find_facts(segments: list[Segment]) -> Facts:
    segments = [item for item in segments if item.text.strip()]
    if not segments:
        return Facts(source="none", notes=["no_text"])
    rows = _rows(segments)
    electronic = next((match[1] for item in segments if not _REFERENCE.search(item.key) for match in _ELECTRONIC.finditer(item.key)), None)
    kind, label, title = _find_type(segments, electronic)
    found, ambiguous = _find_date(segments, rows, kind)
    issuer, ruc = _find_issuer(segments, title, kind)
    if label and label.confidence == LOW:
        kind = "other"
    return Facts(kind, label, found, _find_number(segments, title), issuer, ruc, notes=["ambiguous_date"] if ambiguous else [])
