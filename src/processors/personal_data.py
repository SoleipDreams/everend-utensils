"""Finds personal data in plain text. It knows nothing about PDF files.

A finding is "sure" when a check digit, an unmistakable shape or a clear label supports it, and
"possible" when only its shape does. Values are compared through a key, so "987 654 321" and
"+51 987654321" count as the same telephone.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Iterator

CATEGORIES = ("dni", "ruc", "other_id", "email", "phone", "bank_account", "card", "birth_date", "address", "custom", "unread")


@dataclass(frozen=True)
class Value:
    """What makes two occurrences the same: codes ignore separators, texts ignore case, accents and spaces."""

    key: str
    is_code: bool = True


@dataclass(frozen=True)
class Match:
    category: str
    start: int
    end: int
    sure: bool
    value: Value


# Arial and other fonts draw the hyphen and the soft hyphen, or the space and the fixed one, with the same glyph, and a PDF may give
# back either of them. One character for another, so that positions stay the same.
_PLAIN = {
    **dict.fromkeys([0x00AD, *range(0x2010, 0x2016), 0x2043, 0x2212, 0xFE58, 0xFE63, 0xFF0D], "-"),
    **dict.fromkeys([0x00A0, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000], " "),
}


def plain(text: str) -> str:
    """The same text, with the same length, and a single kind of hyphen and of space."""
    return text if text.isascii() else text.translate(_PLAIN)


# ------------------------------------------------------------------ Check digits


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _weighted(digits: str, weights: Iterable[int]) -> int:
    return sum(int(digit) * weight for digit, weight in zip(digits, weights))


def valid_ruc(digits: str) -> bool:
    if len(digits) != 11 or digits[:2] not in {"10", "15", "16", "17", "20"}:
        return False
    return (11 - _weighted(digits, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)) % 11) % 10 == int(digits[10])


def valid_luhn(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(digits)):
        number = int(digit) * (1 + position % 2)
        total += number - 9 if number > 9 else number
    return total % 10 == 0 and len(set(digits)) > 1


def valid_iban(code: str) -> bool:
    moved = code[4:] + code[:4]
    return int("".join(str(int(character, 36)) for character in moved)) % 97 == 1


def valid_spanish_id(code: str) -> bool:
    number = code[:-1].translate(str.maketrans("XYZ", "012"))
    return number.isdigit() and "TRWAGMYFPDXBNJZSQVHLCKE"[int(number) % 23] == code[-1]


def valid_cpf(digits: str) -> bool:
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    return all(_weighted(digits, range(size + 1, 1, -1)) * 10 % 11 % 10 == int(digits[size]) for size in (9, 10))


def valid_curp(code: str) -> bool:
    alphabet = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"
    total = sum(alphabet.index(character) * (18 - position) for position, character in enumerate(code[:17]))
    return str((10 - total % 10) % 10) == code[17]


def valid_rut(code: str) -> bool:
    total = _weighted(code[-2::-1], (2, 3, 4, 5, 6, 7, 2, 3))
    return "0123456789K0"[11 - total % 11] == code[-1].upper()


def valid_cuit(digits: str) -> bool:
    return (11 - _weighted(digits, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)) % 11) % 11 == int(digits[10])


# ------------------------------------------------------------------------ Labels


def _pattern(source: str) -> re.Pattern[str]:
    return re.compile(source, re.IGNORECASE)


_END = r"(?![^\W\d_])"  # The label ends here: no more letters.
LABELS = {
    "dni": _pattern(
        r"(?<![^\W_])(?:d\s?\.?\s?n\s?\.?\s?i\b\.?|doc(?:umento|\.)?\s+(?:nacional\s+)?de\s+identidad|documento\s+nacional|l\.\s?e\.|"
        r"(?:n[uú]mero|nro\.?|n[°º])\s+de\s+documento|identificad[oa]s?\s+con)" + _END),
    "ruc": _pattern(r"(?<![^\W_])(?:r\.?\s?u\.?\s?c\b\.?|registro\s+[uú]nico\s+de\s+contribuyentes?)" + _END),
    "phone": _pattern(
        r"(?<![^\W_])(?:tel[eé]f(?:ono)?s?|telf?s?|cel(?:ular)?(?:es)?|m[oó]vil(?:es)?|whats?app|wsp|phones?|mobile|cell|fono|fax|fijo|"
        r"telefones?|t[eé]l[eé]phone|t[eé]l|portable|telefon|telefono|handy|cellulare)" + _END),
    "bank_account": _pattern(
        r"(?<![^\W_])(?:cuentas?|cta|ctas|c\.?c\.?i|c[oó]digo\s+(?:de\s+cuenta\s+)?interbancario|(?:bank\s+)?account|acct|a/c|conta|compte|konto(?:nummer)?|conto)" + _END),
    "birth_date": _pattern(
        r"(?<![^\W_])(?:(?:fecha|f)\.?\s*(?:de\s+)?nac(?:imiento)?|nacimiento|nacid[oa]s?(?:\s+el)?|date\s+of\s+birth|birth\s*date|birthday|born(?:\s+on)?|d\.?o\.?b|"
        r"data\s+de\s+nascimento|nascid[oa](?:\s+em)?|date\s+de\s+naissance|n[ée]+\(?e?\)?\s+le|geburtsdatum|geboren(?:\s+am)?|geb|data\s+di\s+nascita|nat[oa]\s+il)" + _END),
    "address": _pattern(
        r"(?<![^\W_])(?:direcci[oó]n(?:\s+(?:actual|domiciliaria|particular|fiscal|de\s+domicilio))?|domicilio(?:\s+(?:actual|real|fiscal|legal))?(?:\s+en)?|domiciliad[oa]\s+en|"
        r"(?<!ip )(?<!mail )(?:home\s+|postal\s+|mailing\s+)?address|endere[cç]o|adresse|anschrift|indirizzo|resid(?:encia|ente\s+en|e\s+en))" + _END),
    "card": _pattern(r"(?<![^\W_])(?:tarjetas?|card|cart[aã]o|carte|karte|visa|mastercard|amex)" + _END),
    "other_id": _pattern(
        r"(?<![^\W_])(?:pasaporte|passport|passaporte|passeport|reisepass(?:nummer)?|carn[eé]t?\s+de\s+extranjer[ií]a|c[eé]dula(?:\s+de\s+(?:ciudadan[ií]a|identidad))?|"
        r"cpf|curp|s\.?s\.?n|social\s+security(?:\s+(?:number|no))?|n\.?i\.?[ef]|cuit|cuil|r\.?u\.?t)" + _END),
}
# Numbers that a label of another kind explains.
_FOREIGN = _pattern(
    r"(?<![^\W_])(?:factura|boleta|recibo|pedido|orden|expediente|c[oó]digo|contrato|p[oó]liza|serie|lote|partida|resoluci[oó]n|oficio|invoice|order|case|"
    r"ref(?:erencia)?|importe|monto|total|p[aá]g(?:ina)?|s/|usd|eur)" + _END)
_PERSON = _pattern(r"(?<![^\W_])(?:se[ñn]or(?:a|ita)?|sra?s?|don|do[ñn]a|identificad[oa]s?|titular(?:es)?|trabajador(?:a|es)?|pacientes?|alumn[oa]s?|clientes?|nombres?|apellidos?|firmantes?|identidad)" + _END)


def _labelled(text: str, start: int, end: int, category: str, limit: int = 40) -> bool:
    """A label of this kind stands just before the value, or in brackets after it, and nothing else explains the number."""
    label = LABELS[category]
    before = text[max(0, start - limit - 45):start]
    last = None
    for last in label.finditer(before):
        pass
    if last is not None:
        between = before[last.end():]
        if len(between) <= limit and "\n\n" not in between and not _FOREIGN.search(between):
            others = (pattern for name, pattern in LABELS.items() if name != category and not {name, category} <= {"dni", "other_id"})
            # In "DNI 12345678 y 87654321" the label is good for both numbers.
            rest = re.sub(r"\d[\d.\-]{5,}\d", "", between)
            if not re.search(r"\d{3}", rest) and not any(pattern.search(between) for pattern in others):
                return True
    after = text[end:end + 24]
    return bool(re.match(r"\s?\(\s?(?:%s)" % label.pattern, after, re.IGNORECASE))


# --------------------------------------------------------------------- Detectors

_BREAK = r"[ .\-]?\n?"
_MONTHS = (
    r"(?:ene|feb|mar|abr|may|jun|jul|ago|set|sep|oct|nov|dic|jan|apr|aug|dec|fev|out|dez|janv|f[ée]vr|avr|mai|juin|juil|ao[uû]t|d[ée]c|m[äa]r|okt|"
    r"gen|mag|giu|lug|ott)[a-zç]*\.?"
)
_DATE = (
    r"(?:\d{1,2}[ ]?[/.\-][ ]?\d{1,2}[ ]?[/.\-][ ]?\d{2,4}|\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}|"
    r"\d{1,2}(?:st|nd|rd|th|er|º|°|\.)?\s+(?:de\s+|of\s+)?" + _MONTHS + r",?\s+(?:de\s+|del\s+)?\d{4}|" + _MONTHS + r"\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})(?!\d)"
)
_STREET = r"(?:av|avda|avenida|jr|jir[oó]n|calle|c/|psje|pasaje|urb|urbanizaci[oó]n|mz|manzana|lote|carretera|plaza|paseo|street|st|road|rd|ave|avenue|lane|blvd|rua|rue|stra[sß]e|via|viale|piazza)"

_IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AT": 20, "BE": 16, "BG": 22, "BR": 29, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28, "EE": 20, "ES": 24, "FI": 18, "FR": 27,
    "GB": 22, "GR": 27, "GT": 28, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IS": 26, "IT": 27, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MT": 31, "NL": 18, "NO": 15, "PL": 28,
    "PT": 25, "RO": 24, "RS": 22, "SA": 24, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "SV": 28, "TR": 26, "UA": 29,
}

_EMAIL = re.compile(
    r"(?<![\w.%+\-])[A-Za-z0-9_%+](?:[\w.%+\-]*[\w%+\-])?(?:[._\-]\n[\w.%+\-]*\w)?\n?@\n?"
    r"[A-Za-z0-9\-]+(?:(?:\.\n?|\n\.|\n(?=[a-z0-9\-]+\.[a-z]))[A-Za-z0-9\-]+)*?\.\n?[A-Za-z]{2,24}(?![A-Za-z0-9\-]|\.[A-Za-z0-9])")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[ \-]?\n?[A-Z0-9]){11,30}")
_CCI = re.compile(r"(?<!\d)(?:\d{3}[ \-]\n?\d{3}[ \-]\n?\d{12}[ \-]\n?\d{2}|\d(?:[ \-]?\n?\d){19})(?![\-]?\d)")
_CARD = re.compile(r"(?<![\d\-])(?:\d{4}(?:[ \-]?\n?\d{4}){3}|3\d{3}[ \-]?\n?\d{6}[ \-]?\n?\d{5}|\d(?:\n?\d){12,18})(?![\-]?\d)")
_CARD_PREFIX = re.compile(r"4|5[1-5]|2[2-7]|3[47]|3[0689]|6")
_CURP = re.compile(r"(?<![A-Za-z0-9])[A-Z][AEIOUX][A-Z]{2}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d(?![A-Za-z0-9])")
_SPANISH = re.compile(r"(?<![A-Za-z0-9.])(?:\d{8}|\d{2}\.\d{3}\.\d{3}|[XYZ][ \-]?\d{7})[ \-]?[A-Z](?![A-Za-z0-9])")
_CPF = re.compile(r"(?<![\d.\-])(?:\d{3}\.\n?\d{3}\.\n?\d{3}-\n?\d{2}|\d{11})(?![\d]|[.\-]\d)")
_CUIT = re.compile(r"(?<![\d\-])(?:20|2[3-7]|30|33|34)-\d{8}-\d(?![\d\-])")
_RUT = re.compile(r"(?<![\d.\-])\d{1,2}\.?\d{3}\.?\d{3}-[\dkK](?![\w\-])")
_SSN = re.compile(r"(?<![\d\-])\d{3}[ \-]?\d{2}[ \-]?\d{4}(?![\d\-])")
_LABELLED_ID = re.compile(r"(?<![A-Za-z0-9])[A-Z]{0,3}[ \-]?\d(?:[.\-]?\d){5,11}(?![A-Za-z0-9])")
_RUC = re.compile(r"(?<!\d)(?:\d{11}|\d(?:[ \-]?\n?\d){10})(?!\d)")
_BANK = re.compile(r"(?<![\d.])(?:\d{3}[ \-]\d{7,8}[ \-]\d[ \-]\d{2}|\d(?:[ \-]?\n?\d){9,19})(?![\d]|[.,]\d)")
_DNI = re.compile(r"(?<![\w.,/])(?:\d{8}|\d{2}\.\d{3}\.\d{3}|\d(?:" + _BREAK + r"\d){7}(?![ .\-]?\d))(?:-[\dA-K])?(?![\w]|[.,/\-]\d)")
_INTERNATIONAL = re.compile(r"(?<![\w+])\(?\+\n?\d{1,3}\)?(?:[ .\-()]{0,3}\n?\d){6,13}(?!\d)")
_MOBILE = re.compile(r"(?<![\w.,/\-])(?:\(?(?:0051|51)\)?[ \-]?)?9\d{2}([ \-.]?)\n?\d{3}\1\n?\d{3}(?![\w]|[.,/\-]\d)")
_LANDLINE = re.compile(r"(?<![\w.])\(0?\d{2,3}\)[ \-]?\n?\d{3,4}[ \-]?\n?\d{3,4}(?!\d)")
_ANY_PHONE = re.compile(r"(?<![\w.,])\(?\d(?:[ .\-()/]{0,2}\n?\d){5,13}(?![\w]|[.,]\d)")
_BIRTH = re.compile(_DATE, re.IGNORECASE)
_ADDRESS = re.compile(r" {0,3}(?:n[°º] *)?([:.\-\t]?)[ \t]{0,3}\n?([^\n\t]{5,140})", re.IGNORECASE)
_ADDRESS_END = _pattern(r"[,;.]?\s+(?:identificad|a quien|en adelante|y de (?:la|una|otra)\b|con (?:dni|ruc|tel)|tel[eé]f|cel(?:ular)?\b|dni\b|ruc\b|e-?mail|correo|quien)|;|(?-i:\.\s+(?=[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+\s+[a-záéíóúñ]+\s))")


def _phone_value(text: str) -> Value:
    digits = _digits(text)
    for prefix in ("0051", "51"):
        if digits.startswith(prefix) and len(digits) - len(prefix) in {8, 9}:
            digits = digits[len(prefix):]
            break
    return Value(digits.lstrip("0") or digits)


def _code(text: str) -> Value:
    return Value(re.sub(r"[^A-Za-z0-9]", "", text).upper())


def _numbers(text: str) -> Iterator[Match]:
    """Numbers and codes, from the most to the least distinctive. The caller drops the ones that overlap."""
    for found in _IBAN.finditer(text):
        size, characters, end = _IBAN_LENGTHS.get(found[0][:2], 0), 0, found.start()
        while end < found.end() and characters < size:
            characters += text[end].isalnum()
            end += 1
        code = _code(text[found.start():end])
        if size and characters == size and valid_iban(code.key) and not text[end:end + 1].isalnum():
            yield Match("bank_account", found.start(), end, True, code)
    for found in _CURP.finditer(text):
        yield Match("other_id", *found.span(), valid_curp(found[0]) or _labelled(text, *found.span(), "other_id"), _code(found[0]))
    for found in _CCI.finditer(text):
        shaped = bool(re.fullmatch(r"\d{3}[ \-]\n?\d{3}[ \-]\n?\d{12}[ \-]\n?\d{2}", found[0]))
        labelled = shaped or _labelled(text, *found.span(), "bank_account")
        if labelled or re.fullmatch(r"0\d{19}", found[0]):
            yield Match("bank_account", *found.span(), labelled, _code(found[0]))
    for found in _CARD.finditer(text):
        digits = _digits(found[0])
        if _CARD_PREFIX.match(digits) and valid_luhn(digits) and not _labelled(text, *found.span(), "bank_account"):
            usual = len(digits) == 16 or (len(digits) == 15 and digits[0] == "3")
            yield Match("card", *found.span(), usual or _labelled(text, *found.span(), "card"), Value(digits))
    for found in _CPF.finditer(text):
        if valid_cpf(_digits(found[0])) and ("." in found[0] or _labelled(text, *found.span(), "other_id")):
            yield Match("other_id", *found.span(), True, _code(found[0]))
    for found in _CUIT.finditer(text):
        if valid_cuit(_digits(found[0])):
            yield Match("other_id", *found.span(), True, _code(found[0]))
    for found in _RUC.finditer(text):
        digits, labelled = _digits(found[0]), _labelled(text, *found.span(), "ruc")
        if labelled or (valid_ruc(digits) and found[0].isdigit() and not _labelled(text, *found.span(), "bank_account")):
            yield Match("ruc", *found.span(), valid_ruc(digits), Value(digits))
    for found in _SPANISH.finditer(text):
        code = _code(found[0])
        if valid_spanish_id(code.key) and (found[0][-2] != " " or any(_labelled(text, *found.span(), name) for name in ("dni", "other_id"))):
            yield Match("other_id", *found.span(), True, code)
    for found in _RUT.finditer(text):
        code = _code(found[0])
        labelled = _labelled(text, *found.span(), "other_id")
        # Without its dots, a RUT looks like a Peruvian DNI followed by its check digit.
        if len(code.key) >= 8 and valid_rut(code.key) and (labelled or "." in found[0]) and not _labelled(text, *found.span(), "dni"):
            yield Match("other_id", *found.span(), True, code)
    for found in _BANK.finditer(text):
        shaped = bool(re.fullmatch(r"\d{3}[ \-]\d{7,8}[ \-]\d[ \-]\d{2}", found[0]))
        if shaped or _labelled(text, *found.span(), "bank_account"):
            yield Match("bank_account", *found.span(), True, _code(found[0]))
    for found in _DNI.finditer(text):
        digits = re.sub(r"-[\dA-K]$", "", found[0])
        if len(_digits(digits)) != 8:
            continue
        if _labelled(text, *found.span(), "dni"):
            yield Match("dni", *found.span(), True, Value(_digits(digits)))
        elif digits.isdigit() and not re.fullmatch(r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])", digits):
            before = text[max(0, found.start() - 80):found.start()].rsplit("\n\n", 1)[-1]
            if _PERSON.search(before) and not _FOREIGN.search(before[-25:]) and not _labelled(text, *found.span(), "phone"):
                yield Match("dni", *found.span(), False, Value(digits))
    for found in _SSN.finditer(text):
        label = LABELS["other_id"].search(text[max(0, found.start() - 40):found.start()])
        if label and re.match(r"s", label[0], re.IGNORECASE) and _labelled(text, *found.span(), "other_id"):
            yield Match("other_id", *found.span(), True, _code(found[0]))
    for found in _LABELLED_ID.finditer(text):
        if _labelled(text, *found.span(), "other_id", 25):
            yield Match("other_id", *found.span(), True, _code(found[0]))
    for found in _INTERNATIONAL.finditer(text):
        if 9 <= len(_digits(found[0])) <= 15:
            yield Match("phone", *found.span(), True, _phone_value(found[0]))
    for found in _MOBILE.finditer(text):
        yield Match("phone", *found.span(), len(_digits(found[0])) > 9 or _labelled(text, *found.span(), "phone"), _phone_value(found[0]))
    for found in _LANDLINE.finditer(text):
        yield Match("phone", *found.span(), _labelled(text, *found.span(), "phone"), _phone_value(found[0]))
    for found in _ANY_PHONE.finditer(text):
        if _labelled(text, *found.span(), "phone", 25):
            yield Match("phone", *found.span(), True, _phone_value(found[0]))


def _addresses(text: str) -> Iterator[Match]:
    for label in LABELS["address"].finditer(text):
        found = _ADDRESS.match(text, label.end())
        if not found:
            continue
        start, end = found.span(2)
        cut = _ADDRESS_END.search(text, start, end)
        end = cut.start() if cut else end
        # An address that goes on in the next line usually leaves a comma or a dash behind.
        following = re.match(r"\n([^\n\t:]{3,100})(?=\n|$)", text[end:end + 102])
        if not cut and following and text[start:end].rstrip().endswith((",", "-")):
            end += following.end()
        value = text[start:end].rstrip(" ,;.-\n")
        street = re.search(r"(?<![^\W_])" + _STREET + _END, value, re.IGNORECASE)
        if len(value) < 5 or "@" in value or "://" in value or not (street or re.search(r"\d", value)):
            continue
        marked = found[1] in {":", "\t"} or bool(re.search(r"domiciliad|resid|\ben$", label[0], re.IGNORECASE))
        if marked or street and street.start() == 0:
            yield Match("address", start, start + len(value), found[1] in {":", "\t"}, Value(squeeze(value), False))


def detect(text: str) -> list[Match]:
    """Everything found in a text, in order. Numbers never overlap each other; an address may contain some."""
    text = plain(text)
    result: list[Match] = []
    taken: list[tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return all(end <= left or start >= right for left, right in taken)

    for found in _EMAIL.finditer(text) if "@" in text else ():
        taken.append(found.span())
        result.append(Match("email", *found.span(), True, Value(squeeze(found[0]), False)))
    if re.search(r"\d", text):
        for found in _BIRTH.finditer(text):
            if free(*found.span()) and _labelled(text, *found.span(), "birth_date", 25):
                taken.append(found.span())
                result.append(Match("birth_date", *found.span(), True, Value(squeeze(found[0]), False)))
        for match in _numbers(text):
            if free(match.start, match.end):
                taken.append((match.start, match.end))
                result.append(match)
    result.extend(_addresses(text))
    return sorted(result, key=lambda match: (match.start, match.end))


# -------------------------------------------------------------- The same value elsewhere


def _fold(text: str) -> str:
    if text.isascii():
        return text.lower()
    return "".join(character for character in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(character))


def squeeze(text: str) -> str:
    """Case, accents, spaces, words cut at the end of a line and hyphens between letters make no difference."""
    text = re.sub(r"[\u200b-\u200d\u2060\ufeff]", "", plain(text))
    text = re.sub(r"(?<=\w)-\n(?=\w)", "", text)
    if "@" not in text:  # Inside a word, a hyphen may be a soft one that nobody sees.
        text = re.sub(r"(?<=[^\W\d_])-(?=[^\W\d_])", "", text)
    return re.sub(r"\s+", "", _fold(text))


def custom_value(word: str) -> Value | None:
    """What a person typed. Numbers match whatever their separators are. Too short to look for: None."""
    word = re.sub(r"^\W+|\W+$", "", plain(word).strip())
    if sum(character.isalnum() for character in word) < 2:
        return None
    if re.fullmatch(r"[\d\s.\-/()]+", word):
        return Value(_digits(word))
    return Value(squeeze(word), False)


def _breaks_word(character: str) -> bool:
    """Chinese, Japanese and Korean do not separate words, so a neighbour letter says nothing."""
    return character.isalnum() and not (0x2E80 <= ord(character) <= 0xD7FF or 0xF900 <= ord(character) <= 0xFAFF or ord(character) >= 0x20000)


class SearchableText:
    """A text prepared to look for many values in it."""

    def __init__(self, text: str) -> None:
        self.text = text = plain(text)
        if text.isascii():
            self._letters = re.sub(r"[^a-z0-9]", "", text.lower())
            self._places = [found.start() for found in re.finditer(r"[A-Za-z0-9]", text)]
        else:
            letters, places = [], []
            for index, character in enumerate(text):
                for folded in _fold(character):
                    if folded.isalnum():
                        letters.append(folded)
                        places.append(index)
            self._letters, self._places = "".join(letters), places

    def find_all(self, needles: "Needles") -> Iterator[tuple[Value, int, int]]:
        """Look for many values at once: a value can only start where a word or a number starts."""
        text, letters, places = self.text, self._letters, self._places
        for position, place in enumerate(places):
            if letters[position:position + 2] not in needles.starts:
                continue
            if place:
                before, own = text[place - 1], text[place]
                if before.isalnum() and before.isdigit() == own.isdigit() and _breaks_word(before) and _breaks_word(own):
                    continue
            for size, values in needles.by_size.items():
                for value in values.get(letters[position:position + size], ()):
                    start, end = place, places[position + size - 1] + 1
                    if self._matches(value, position, size, start, end):
                        yield value, start, end

    def find(self, value: Value) -> Iterator[tuple[int, int]]:
        needle = _needle(value)
        position = self._letters.find(needle) if needle else -1
        while position >= 0:
            start, end = self._places[position], self._places[position + len(needle) - 1] + 1
            if self._matches(value, position, len(needle), start, end):
                yield start, end
                position = self._letters.find(needle, position + len(needle))
            else:
                position = self._letters.find(needle, position + 1)

    def _matches(self, value: Value, position: int, size: int, start: int, end: int) -> bool:
        text = self.text
        before, after = text[start - 1:start], text[end:end + 1]
        if value.is_code:
            if any(near and (near.isdigit() or near.isalpha() and own.isalpha()) for near, own in ((before, text[start]), (after, text[end - 1]))):
                return False
            if end - start == size:
                return True
            places = self._places[position:position + size]
            return all(right - left <= 4 and not text[left + 1:right].strip(" .-/()\n") and "\n\n" not in text[left + 1:right] for left, right in zip(places, places[1:]))
        if before and _breaks_word(before) and _breaks_word(text[start]) or after and _breaks_word(after) and _breaks_word(text[end - 1]):
            return False
        if "@" in value.key and (before and before in "._%+-" or after == "-" or after == "." and text[end + 1:end + 2].isalnum()):
            return False
        return squeeze(text[start:end]) == value.key

    def contains_any(self, needles: "Needles") -> bool:
        return next(self.find_all(needles), None) is not None


def _needle(value: Value) -> str:
    return value.key.lower() if value.is_code else "".join(filter(str.isalnum, value.key))


class Needles:
    """Values prepared to be looked for in many texts."""

    def __init__(self, values: Iterable[Value]) -> None:
        self.by_size: dict[int, dict[str, list[Value]]] = {}
        self.starts: set[str] = set()
        for value in values:
            needle = _needle(value)
            if needle:
                self.by_size.setdefault(len(needle), {}).setdefault(needle, []).append(value)
                self.starts.add(needle[:2])

    def __bool__(self) -> bool:
        return bool(self.by_size)


def cover(text: str, values: Iterable[Value], replacement: str = "•••") -> str:
    """The text without any of the values."""
    for value in values:
        for start, end in reversed(list(SearchableText(text).find(value))):
            text = text[:start] + replacement + text[end:]
    return text


def mask(category: str, text: str) -> str:
    """Enough to recognise a value that is already known, and not enough to learn it."""
    if category == "email":
        name, _, domain = re.sub(r"\s", "", text).partition("@")
        return f"{name[:1]}•••@•••.{domain.rsplit('.', 1)[-1]}"
    if category in {"address", "custom", "birth_date", "unread"}:
        return "•••"
    characters = re.sub(r"\W", "", text)
    return "•" * max(3, len(characters) - 2) + characters[-2:]


