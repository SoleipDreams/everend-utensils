"""Lectura de tablas XLSX y CSV con la biblioteca estándar. Los valores salen como texto, igual que se ven en Excel."""

from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional
from xml.parsers import expat

from .excel_format import Regional, display_number, regional_settings


EXTENSIONS = (".xlsx", ".csv")
MAX_PART = 80 * 1024 * 1024
MAX_CSV = 50 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_ROWS = 20000
MAX_COLUMNS = 500
MAX_CELL = 32767
_DAMAGED = "La tabla está dañada o no es un archivo de Excel válido."


@dataclass
class Table:
    """Filas con su número real en el archivo. Las que están vacías no aparecen."""

    rows: list[tuple[int, list[str]]]
    sheets: list[str] = field(default_factory=list)
    sheet: Optional[str] = None
    # Celdas (fila, columna) cuyo valor no se conoce: un error o una fórmula que nadie calculó.
    broken: set[tuple[int, int]] = field(default_factory=set)


def read_table(path: Path, sheet: Optional[str] = None, regional: Optional[Regional] = None) -> Table:
    extension = path.suffix.lower()
    if extension == ".csv":
        return _read_csv(path)
    if extension == ".xlsx":
        return _read_xlsx(path, sheet, regional or regional_settings())
    if extension in {".xls", ".xlsm", ".xlsb", ".ods", ".numbers"}:
        raise ValueError(f"No se pueden leer tablas {extension}. Ábrela y guárdala como «Libro de Excel (.xlsx)» o CSV.")
    raise ValueError("La tabla debe ser un archivo .xlsx o .csv.")


def column_letter(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


# --------------------------------------------------------------------- CSV
def _decode(data: bytes) -> str:
    for mark, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(mark):
            return data.decode(encoding, errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _separator(text: str) -> str:
    """El que divide más filas en la misma cantidad de columnas."""
    lines = text[:200_000]
    best, best_score = ",", 0.0
    for candidate in (",", ";", "\t"):
        try:
            sizes = [len(row) for _, row in zip(range(60), csv.reader(io.StringIO(lines), delimiter=candidate)) if any(cell.strip() for cell in row)]
        except csv.Error:
            continue
        if not sizes:
            continue
        # La cabecera dice cuántas columnas hay; una coma decimal o dentro de un texto no la divide.
        header = sizes[0]
        same = sum(size == header for size in sizes) / len(sizes)
        score = same * header if header > 1 else 0.0
        if score > best_score:
            best, best_score = candidate, score
    return best


def _read_csv(path: Path) -> Table:
    if path.stat().st_size > MAX_CSV:
        raise ValueError("La tabla es demasiado grande.")
    text = _decode(path.read_bytes()).replace("\0", "")
    first = 0
    declared = re.match(r'"?sep=(.)"?\r?\n', text, re.IGNORECASE)
    if declared:
        text, first = text[declared.end():], 1
    separator = declared[1] if declared else _separator(text)
    rows: list[tuple[int, list[str]]] = []
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
    try:
        for number, row in enumerate(reader, start=1 + first):
            _limit(number, len(row))
            values = [cell[:MAX_CELL].strip() for cell in row]
            if any(values):
                rows.append((number, values))
    except csv.Error as exc:
        raise ValueError("No se pudo leer el CSV. Revisa que las comillas estén completas.") from exc
    return Table(rows)


def _limit(row: int, columns: int) -> None:
    if row > MAX_ROWS:
        raise ValueError(f"La tabla tiene más de {MAX_ROWS} filas. Divídela en varias.")
    if columns > MAX_COLUMNS:
        raise ValueError(f"La tabla tiene más de {MAX_COLUMNS} columnas.")


# -------------------------------------------------------------------- XLSX
class _Handler:
    """Recibe las etiquetas de una parte del libro, sin el espacio de nombres."""

    def start(self, name: str, attributes: dict[str, str]) -> None: ...

    def end(self, name: str) -> None: ...

    def text(self, value: str) -> None: ...


def _integer(value: Optional[str], default: int = 0) -> int:
    return int(value) if value and value.isascii() and value.isdigit() else default


def _parse(data: bytes, handler: _Handler) -> None:
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True

    def refuse(*_: Any) -> None:
        # Ningún libro de Excel declara un DOCTYPE; con él llegan las entidades que se expanden o leen otros archivos.
        raise ValueError("La tabla contiene declaraciones XML que no son seguras.")

    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.ExternalEntityRefHandler = refuse
    # «r:id» es la relación de una hoja; se distingue así de un «id» corriente.
    parser.StartElementHandler = lambda name, attributes: handler.start(
        name.rpartition(" ")[2], {"rel" if key.endswith(" id") else key.rpartition(" ")[2]: value for key, value in attributes.items()})
    parser.EndElementHandler = lambda name: handler.end(name.rpartition(" ")[2])
    parser.CharacterDataHandler = handler.text
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise ValueError(_DAMAGED) from exc


class _Archive:
    def __init__(self, path: Path) -> None:
        with open(path, "rb") as source:
            if source.read(8) == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                raise ValueError("La tabla tiene contraseña o es de una versión antigua de Excel. Guárdala sin contraseña como «Libro de Excel (.xlsx)».")
        try:
            self.archive = zipfile.ZipFile(path)
        except zipfile.BadZipFile as exc:
            raise ValueError(_DAMAGED) from exc
        self.names = {info.filename.replace("\\", "/").lstrip("/").casefold(): info for info in self.archive.infolist()[:MAX_ENTRIES + 1]}
        if len(self.names) > MAX_ENTRIES:
            self.archive.close()
            raise ValueError("La tabla contiene demasiadas partes.")

    def read(self, name: str, required: bool = True) -> bytes:
        info = self.names.get(name.casefold())
        if info is None:
            if required:
                raise ValueError(_DAMAGED)
            return b""
        try:
            with self.archive.open(info) as part:
                # El tamaño declarado puede mentir, así que se limita lo que realmente se descomprime.
                data = part.read(MAX_PART + 1)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError) as exc:
            raise ValueError(_DAMAGED) from exc
        except Exception as exc:  # noqa: BLE001 - zlib.error y similares
            raise ValueError(_DAMAGED) from exc
        if len(data) > MAX_PART:
            raise ValueError("La tabla es demasiado grande.")
        return data


class _Workbook(_Handler):
    def __init__(self) -> None:
        self.sheets: list[tuple[str, str, bool]] = []
        self.date1904 = False

    def start(self, name: str, attributes: dict[str, str]) -> None:
        if name == "sheet":
            self.sheets.append((attributes.get("name", ""), attributes.get("rel", ""), attributes.get("state", "visible") == "visible"))
        elif name == "workbookPr":
            self.date1904 = attributes.get("date1904", "0").lower() in {"1", "true"}


class _Relations(_Handler):
    def __init__(self) -> None:
        self.targets: dict[str, tuple[str, str]] = {}

    def start(self, name: str, attributes: dict[str, str]) -> None:
        if name == "Relationship" and attributes.get("TargetMode") != "External":
            self.targets[attributes.get("Id", "")] = (attributes.get("Type", "").rpartition("/")[2], attributes.get("Target", ""))


class _Styles(_Handler):
    def __init__(self) -> None:
        self.codes: dict[int, str] = {}
        self.styles: list[int] = []
        self.inside = False

    def start(self, name: str, attributes: dict[str, str]) -> None:
        if name == "numFmt":
            self.codes[_integer(attributes.get("numFmtId"))] = attributes.get("formatCode", "")
        elif name == "cellXfs":
            self.inside = True
        elif name == "xf" and self.inside:
            self.styles.append(_integer(attributes.get("numFmtId")))

    def end(self, name: str) -> None:
        if name == "cellXfs":
            self.inside = False


class _Strings(_Handler):
    """Textos compartidos. Las guías fonéticas (rPh) no se ven en la celda."""

    def __init__(self) -> None:
        self.values: list[str] = []
        self.parts: list[str] = []
        self.reading = self.phonetic = False

    def start(self, name: str, attributes: dict[str, str]) -> None:
        if name == "si":
            self.parts = []
        elif name == "rPh":
            self.phonetic = True
        elif name == "t":
            self.reading = not self.phonetic

    def end(self, name: str) -> None:
        if name == "si":
            self.values.append(_unescape("".join(self.parts))[:MAX_CELL])
        elif name == "rPh":
            self.phonetic = False
        elif name == "t":
            self.reading = False

    def text(self, value: str) -> None:
        if self.reading:
            self.parts.append(value)


class _Sheet(_Handler):
    def __init__(self, convert: Callable[[str, str, int], Optional[str]]) -> None:
        self.convert = convert
        self.rows: list[tuple[int, list[str]]] = []
        self.broken: set[tuple[int, int]] = set()
        self.row = 0
        self.column = -1
        self.cells: dict[int, str] = {}
        self.kind, self.style = "n", 0
        self.value: list[str] = []
        self.formula = self.reading = self.phonetic = self.in_cell = self.damaged = False

    def _lost(self) -> None:
        self.broken.add((self.row, self.column))
        self.damaged = True

    def start(self, name: str, attributes: dict[str, str]) -> None:
        if name == "row":
            self.row = _integer(attributes.get("r"), self.row + 1)
            self.column, self.cells, self.damaged = -1, {}, False
        elif name == "c":
            place = re.match(r"([A-Za-z]{1,3})\d+$", attributes.get("r", ""))
            if place:
                self.column = 0
                for letter in place[1].upper():
                    self.column = self.column * 26 + ord(letter) - 64
                self.column -= 1
            else:
                self.column += 1
            self.kind, self.style = attributes.get("t", "n"), _integer(attributes.get("s"))
            self.value, self.formula, self.in_cell = [], False, True
        elif self.in_cell and name == "f":
            self.formula = True
        elif self.in_cell and name == "rPh":
            self.phonetic = True
        elif self.in_cell and name in {"v", "t"}:
            self.reading = not self.phonetic

    def text(self, value: str) -> None:
        if self.reading:
            self.value.append(value)

    def end(self, name: str) -> None:
        if name in {"v", "t"}:
            self.reading = False
        elif name == "rPh":
            self.phonetic = False
        elif name == "c":
            self.in_cell = False
            raw = "".join(self.value)
            if raw:
                shown = self.convert(self.kind, raw, self.style)
                if shown is None:
                    self._lost()
                    shown = ""
                if shown.strip():
                    _limit(self.row, self.column + 1)
                    self.cells[self.column] = shown[:MAX_CELL].strip()
            elif self.formula and self.kind != "str":
                self._lost()
        elif name == "row" and (self.cells or self.damaged):
            values = [""] * (max(self.cells, default=0) + 1)
            for column, value in self.cells.items():
                values[column] = value
            self.rows.append((self.row, values))


def _unescape(text: str) -> str:
    """Excel guarda los caracteres de control como _x000D_."""
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda match: chr(int(match[1], 16)) if int(match[1], 16) in {9, 10, 13} or int(match[1], 16) == 0x5F else "", text)


def _target(base: str, target: str) -> str:
    joined = target.lstrip("/") if target.startswith("/") else posixpath.join(posixpath.dirname(base), target)
    return posixpath.normpath(joined)


def _relations(archive: _Archive, part: str, required: bool = True) -> dict[str, tuple[str, str]]:
    folder, name = posixpath.split(part)
    relations = _Relations()
    data = archive.read(posixpath.join(folder, "_rels", f"{name}.rels"), required)
    if data:
        _parse(data, relations)
    return {key: (kind, _target(part, target)) for key, (kind, target) in relations.targets.items()}


def _read_xlsx(path: Path, wanted: Optional[str], regional: Regional) -> Table:
    archive = _Archive(path)
    try:
        return _read_workbook(archive, wanted, regional)
    except (IndexError, KeyError, OverflowError) as exc:
        raise ValueError(_DAMAGED) from exc
    finally:
        archive.archive.close()


def _read_workbook(archive: _Archive, wanted: Optional[str], regional: Regional) -> Table:
    main = next((target for kind, target in _relations(archive, "", required=True).values() if kind == "officeDocument"), "xl/workbook.xml")
    workbook = _Workbook()
    _parse(archive.read(main), workbook)
    relations = _relations(archive, main)
    # Las hojas de gráficos no tienen celdas.
    sheets = [(name, relations[rel][1], visible) for name, rel, visible in workbook.sheets if rel in relations and relations[rel][0] == "worksheet"]
    if not sheets:
        raise ValueError("El libro de Excel no tiene hojas con datos.")
    names = [name for name, _, visible in sheets if visible] or [name for name, _, _ in sheets]
    if wanted:
        chosen = next((entry for entry in sheets if entry[0].casefold() == wanted.strip().casefold()), None)
        if chosen is None:
            raise ValueError(f"El libro no tiene una hoja llamada «{wanted}». Hojas: {', '.join(names)}.")
    else:
        chosen = next(entry for entry in sheets if entry[0] == names[0])

    parts = {kind: target for kind, target in relations.values()}
    strings, styles = _Strings(), _Styles()
    for handler, kind in ((strings, "sharedStrings"), (styles, "styles")):
        if kind in parts and (data := archive.read(parts[kind], required=False)):
            _parse(data, handler)

    def convert(kind: str, raw: str, style: int) -> Optional[str]:
        """None cuando la celda contiene un error."""
        if kind == "s":
            return strings.values[_integer(raw.strip(), len(strings.values))]
        if kind in {"str", "inlineStr"}:
            return _unescape(raw)
        if kind == "b":
            return regional.true if raw.strip() in {"1", "true"} else regional.false
        if kind == "e":
            return None
        number = styles.styles[style] if style < len(styles.styles) else 0
        if kind == "d":
            try:
                moment = datetime.fromisoformat(raw.strip()).replace(tzinfo=None)
            except ValueError:
                return raw
            raw = str((moment - datetime(1904, 1, 1) if workbook.date1904 else moment - datetime(1899, 12, 30)) / timedelta(days=1))
            number = number or 14
        return display_number(raw, number, styles.codes.get(number), workbook.date1904, regional)

    reader = _Sheet(convert)
    _parse(archive.read(chosen[1]), reader)
    return Table(sorted(reader.rows), names if chosen[0] in names else [*names, chosen[0]], chosen[0], reader.broken)

