"""Muestra un número de Excel con el formato de su celda.

Cubre lo habitual en planillas: fechas, horas, decimales, miles, porcentajes, moneda y ceros a la izquierda.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional


@dataclass(frozen=True)
class Regional:
    """Lo que Excel toma de la configuración del equipo."""

    decimal: str = "."
    thousands: str = ","
    short_date: str = "dd/mm/yyyy"
    language: str = "es"
    true: str = "VERDADERO"
    false: str = "FALSO"


_MONTHS = {
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "en": "January February March April May June July August September October November December",
    "pt": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
    "it": "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
}
_DAYS = {
    "es": "lunes martes miércoles jueves viernes sábado domingo", "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday",
    "pt": "segunda-feira terça-feira quarta-feira quinta-feira sexta-feira sábado domingo", "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche",
    "de": "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag", "it": "lunedì martedì mercoledì giovedì venerdì sabato domenica",
}
_LANGUAGE_CODES = {0x0A: "es", 0x09: "en", 0x16: "pt", 0x0C: "fr", 0x07: "de", 0x10: "it"}
_BOOLEANS = {"es": ("VERDADERO", "FALSO"), "en": ("TRUE", "FALSE"), "pt": ("VERDADEIRO", "FALSO"), "fr": ("VRAI", "FAUX"), "de": ("WAHR", "FALSCH"), "it": ("VERO", "FALSO")}

_BUILT_IN = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??",
    15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss",
    37: "#,##0;-#,##0", 38: "#,##0;-#,##0", 39: "#,##0.00;-#,##0.00", 40: "#,##0.00;-#,##0.00",
    41: "#,##0;-#,##0;-", 42: "#,##0;-#,##0;-", 43: "#,##0.00;-#,##0.00;-", 44: "#,##0.00;-#,##0.00;-",
    45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 48: "##0.0E+0", 49: "@",
}
# Literal entre comillas, carácter escapado, corchetes, relleno, y después los símbolos propiamente dichos.
_TOKEN = re.compile(r'"([^"]*)"|\\(.)|\[([^\]]*)\]|_.|\*.|(AM/PM|A/P)|(General)|([yY]+|[eE]++(?![+-])|[mM]+|[dD]+|[hH]+|[sS]+(?:\.0+)?)|(.)', re.IGNORECASE | re.DOTALL)
_ELAPSED = re.compile(r"h+|m+|s+", re.IGNORECASE)


def regional_settings() -> Regional:
    """En Windows, los separadores y la fecha corta que usa Excel en este equipo."""
    if os.name != "nt":
        return Regional()
    try:
        import ctypes

        def read(kind: int) -> str:
            buffer = ctypes.create_unicode_buffer(85)
            return buffer.value if ctypes.windll.kernel32.GetLocaleInfoEx(None, kind, buffer, 85) else ""

        language = read(0x59)[:2]
        yes, no = _BOOLEANS.get(language, _BOOLEANS["es"])
        return Regional(read(0x0E) or ".", read(0x0F) or ",", (read(0x1F) or "dd/mm/yyyy").replace("'", '"').lower(), language if language in _MONTHS else "es", yes, no)
    except (OSError, AttributeError):
        return Regional()


def display_number(raw: str, format_id: int, code: Optional[str], date1904: bool = False, regional: Regional = Regional()) -> str:
    try:
        number = Decimal(raw.strip())
        if not number.is_finite() or abs(number.adjusted()) > 300 and number:
            return raw
    except InvalidOperation:
        return raw
    if code is None:
        code = regional.short_date if format_id == 14 else f"{regional.short_date} h:mm" if format_id == 22 else _BUILT_IN.get(format_id, "General")
    sections = _sections(code)
    section, negative = _choose(sections, number)
    tokens = _tokens(section)
    if any(kind in {"date", "ampm", "elapsed"} for kind, _ in tokens):
        shown = _date(number, tokens, date1904, regional)
        return shown if shown is not None else _general(number, regional)
    return _number(abs(number) if negative else number, tokens, regional)


def _sections(code: str) -> list[str]:
    parts, current, index = [], "", 0
    while index < len(code):
        character = code[index]
        if character == '"':
            end = code.find('"', index + 1)
            end = len(code) if end < 0 else end + 1
            current += code[index:end]
            index = end
            continue
        if character in "\\_*":
            current += code[index:index + 2]
            index += 2
            continue
        if character == ";":
            parts.append(current)
            current = ""
        else:
            current += character
        index += 1
    return [*parts, current]


def _choose(sections: list[str], number: Decimal) -> tuple[str, bool]:
    """La parte del formato que corresponde al número y si el signo ya lo pone ella."""
    conditions = [re.search(r"\[(<=|>=|<>|<|>|=)(-?[\d.]+)\]", section) for section in sections]
    if any(conditions):
        for section, condition in zip(sections, conditions):
            if condition is None:
                return section, False
            limit = Decimal(condition[2])
            if {"<": number < limit, ">": number > limit, "=": number == limit, "<=": number <= limit, ">=": number >= limit, "<>": number != limit}[condition[1]]:
                return section, False
        return sections[-1], False
    if number < 0 and len(sections) > 1:
        return sections[1], True
    if number == 0 and len(sections) > 2:
        return sections[2], False
    return sections[0], False


def _tokens(section: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    for match in _TOKEN.finditer(section):
        quoted, escaped, bracket, ampm, general, date, other = match.groups()
        if quoted is not None or escaped is not None:
            tokens.append(("text", quoted if quoted is not None else escaped))
        elif bracket is not None:
            if bracket.startswith("$"):
                symbol, _, locale = bracket[1:].partition("-")
                if locale:
                    tokens.append(("locale", locale))
                if symbol:
                    tokens.append(("text", symbol))
            elif _ELAPSED.fullmatch(bracket):
                tokens.append(("elapsed", bracket.lower()))
        elif ampm:
            tokens.append(("ampm", ampm))
        elif general:
            tokens.append(("general", ""))
        elif date:
            # «e» también aparece en 0.00E+00, pero ahí lleva un signo detrás.
            tokens.append(("date", date.lower()))
        elif other:
            tokens.append(("symbol", other))
        elif match[0].startswith("_") or match[0] == "* ":
            tokens.append(("text", " "))
    return tokens


# ----------------------------------------------------------------- Números
def _general(number: Decimal, regional: Regional) -> str:
    if number == number.to_integral_value():
        # Excel abrevia los números muy largos; en un documento hacen falta todas las cifras.
        return str(int(number))
    digits = max(0, 10 - max(0, number.adjusted() + 1)) if number.adjusted() >= -4 else 15
    rounded = number.quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)
    text = f"{rounded:f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text).replace(".", regional.decimal)


def _number(number: Decimal, tokens: list[tuple[str, str]], regional: Regional) -> str:
    symbols = "".join(value for kind, value in tokens if kind == "symbol")
    if any(kind == "general" for kind, _ in tokens) or "@" in symbols or "/" in symbols and "?" in symbols:
        shown = _general(number, regional)
        return "".join(value if kind == "text" else shown if kind == "general" or value == "@" else "" for kind, value in tokens).strip() or shown
    mask = re.search(r"[#0?][#0?,]*(?:\.[#0?]*)?,*|\.[#0?]+", symbols)
    if mask is None:
        return "".join(value for kind, value in tokens if kind in {"text", "symbol"}).strip()
    whole, _, decimals = mask[0].rstrip(",").partition(".")
    number *= Decimal(100) ** symbols.count("%")
    number /= Decimal(1000) ** (len(mask[0]) - len(mask[0].rstrip(",")))
    exponent = re.search(r"[eE]([+-])([0#]+)", symbols)
    power = ""
    if exponent:
        shift = number.adjusted() - max(0, sum(character in "0#?" for character in whole) - 1) if number else 0
        number = number.scaleb(-shift)
        power = "E" + ("-" if shift < 0 else "+" if exponent[1] == "+" else "") + str(abs(shift)).zfill(len(exponent[2]))
    number = number.quantize(Decimal(1).scaleb(-len(decimals)), ROUND_HALF_UP)
    sign = "-" if number < 0 else ""
    integer, _, fraction = f"{abs(number):f}".partition(".")
    required = sum(character == "0" for character in whole)
    integer = (integer.lstrip("0") or "").zfill(required) if required else integer.lstrip("0")
    while len(fraction) > decimals.rfind("0") + 1 and fraction.endswith("0"):
        fraction = fraction[:-1]
    if "," in whole:
        integer = re.sub(r"(?<=\d)(?=(?:\d{3})+$)", lambda _: regional.thousands, integer)
    body = integer + (regional.decimal + fraction if fraction else "") + power

    # Los textos que rodean a las cifras se quedan donde estaban; los del medio, como en «000-000», entre ellas.
    slots = [index for index, (kind, value) in enumerate(tokens) if kind == "symbol" and value in "#0?"]
    inner = [value for index, (kind, value) in enumerate(tokens) if slots[0] < index < slots[-1] and (kind == "text" or kind == "symbol" and value not in "#0?,.%eE+")]
    if inner and not fraction and not power and "," not in whole:
        body = _interleave(integer, tokens[slots[0]:slots[-1] + 1])
    before = "".join(value for kind, value in tokens[:slots[0]] if kind == "text" or kind == "symbol" and value not in ",.")
    after = "".join(value for kind, value in tokens[slots[-1] + 1:] if kind == "text" or kind == "symbol" and value not in ",.eE+")
    return re.sub(" {2,}", " ", sign + before + body + after).strip()


def _interleave(digits: str, tokens: list[tuple[str, str]]) -> str:
    result: list[str] = []
    left = list(digits)
    for position in range(len(tokens) - 1, -1, -1):
        kind, value = tokens[position]
        if kind == "symbol" and value in "#0?":
            if left:
                result.append(left.pop())
        elif left:
            result.append(value)
    return "".join(left) + "".join(piece for piece in reversed(result))


# ------------------------------------------------------------------ Fechas
def _date(number: Decimal, tokens: list[tuple[str, str]], date1904: bool, regional: Regional) -> Optional[str]:
    if number < 0 or number >= 2958466:
        return None
    fraction = max((len(value.partition(".")[2]) for kind, value in tokens if kind == "date" and value.startswith("s")), default=0)
    step = Decimal(1).scaleb(-fraction)
    seconds = (number * 86400).quantize(step, ROUND_HALF_UP)
    days, rest = divmod(seconds, 86400)
    leap = not date1904 and int(days) == 60  # Excel cree que 1900 fue bisiesto.
    base = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 31) if days < 60 else datetime(1899, 12, 30)
    moment = base + timedelta(days=int(days))
    hour, minute, second = int(rest // 3600), int(rest % 3600 // 60), rest % 60
    day, month, year = (29, 2, 1900) if leap else (moment.day, moment.month, moment.year)
    language = regional.language
    for kind, value in tokens:
        if kind == "locale":
            try:
                language = _LANGUAGE_CODES.get(int(value.split(",")[0], 16) & 0x3FF, language)
            except ValueError:
                pass
    months, names = _MONTHS[language].split(), _DAYS[language].split()
    twelve = any(kind == "ampm" for kind, _ in tokens)
    output = []
    clock = [index for index, (kind, value) in enumerate(tokens) if kind in {"date", "elapsed"}]
    for index, (kind, value) in enumerate(tokens):
        if kind in {"text", "symbol"}:
            output.append(regional.decimal if value == "." and kind == "symbol" and index and tokens[index - 1][1].startswith("s") else value)
        elif kind == "ampm":
            output.append(("AM" if hour < 12 else "PM") if len(value) > 3 else "A" if hour < 12 else "P")
        elif kind == "elapsed":
            total = {"h": seconds // 3600, "m": seconds // 60, "s": seconds}[value[0]]
            output.append(str(int(total)).zfill(len(value)))
        elif kind == "date":
            size, letter = len(value), value[0]
            place = clock.index(index)
            near = [tokens[clock[other]][1][0] for other in (place - 1, place + 1) if 0 <= other < len(clock)]
            previous = tokens[clock[place - 1]][1][0] if place else ""
            following = tokens[clock[place + 1]][1][0] if place + 1 < len(clock) else ""
            if letter == "m" and near and size <= 2 and (previous == "h" or following == "s"):
                output.append(str(minute).zfill(size))
            elif letter in "ye":
                output.append(f"{year % 100:02d}" if letter == "y" and size <= 2 else f"{year:04d}")
            elif letter == "m":
                output.append(str(month).zfill(size) if size <= 2 else months[month - 1][:3] if size == 3 else months[month - 1][0].upper() if size == 5 else months[month - 1])
            elif letter == "d":
                weekday = names[(int(days) + (4 if date1904 else 5)) % 7]
                output.append(str(day).zfill(size) if size <= 2 else weekday[:3] if size == 3 else weekday)
            elif letter == "h":
                output.append(str((hour % 12 or 12) if twelve else hour).zfill(min(size, 2)))
            else:
                whole, _, part = value.partition(".")
                output.append(str(int(second)).zfill(len(whole)) + (regional.decimal + f"{second % 1:.{len(part)}f}"[2:] if part else ""))
    return "".join(output).strip()
