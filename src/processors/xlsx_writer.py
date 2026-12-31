"""Escritura mínima de libros XLSX con la biblioteca estándar."""

import re
import zipfile
from pathlib import Path
from typing import Iterable, Optional
from xml.sax.saxutils import escape

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RELATIONS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def cell_number(text: str) -> Optional[str]:
    """Convierte solo números inequívocos: «007» y «1.234» se conservan como texto."""
    value = text.strip().replace("\u2212", "-")
    if re.fullmatch(r"-?(0|[1-9]\d{0,14})", value):
        return value
    match = re.fullmatch(r"(-?(?:0|[1-9]\d{0,11}))[.,](\d{1,2}|\d{4,6})", value)
    if match:
        return f"{match[1]}.{match[2]}"
    # Con los dos separadores no hay duda de cuál es el decimal.
    match = re.fullmatch(r"(-?[1-9]\d{0,2}(?:([.,])\d{3})(?:\2\d{3})*)([.,])(\d{1,6})", value)
    if match and match[2] != match[3]:
        return f"{match[1].replace(match[2], '')}.{match[4]}"
    return None


def _column(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _sheet(rows: list[list[str]]) -> str:
    widths = [0] * max((len(row) for row in rows), default=1)
    body = []
    for number, row in enumerate(rows, start=1):
        cells = []
        for index, raw in enumerate(row):
            text = _CONTROL.sub("", str(raw or "")).strip()
            if not text:
                continue
            widths[index] = max(widths[index], *(len(part) for part in text.splitlines()))
            place, style = f"{_column(index)}{number}", ' s="1"' if number == 1 else ' s="2"' if "\n" in text else ""
            value = cell_number(text) if number > 1 else None
            if value is not None:
                cells.append(f'<c r="{place}"{style}><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{place}" t="inlineStr"{style}><is><t xml:space="preserve">{escape(text[:32767])}</t></is></c>')
        body.append(f'<row r="{number}">{"".join(cells)}</row>')
    columns = "".join(f'<col min="{i}" max="{i}" width="{min(60, max(9, width + 2))}" customWidth="1"/>' for i, width in enumerate(widths, start=1))
    return (
        f'{_XML}<worksheet xmlns="{_MAIN}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        f"</sheetView></sheetViews><cols>{columns}</cols><sheetData>{''.join(body)}</sheetData></worksheet>"
    )


def write_workbook(path: Path, sheets: Iterable[tuple[str, list[list[str]]]]) -> Path:
    """Guarda hojas (nombre, filas). La primera fila va en negrita y queda fija."""
    entries = []
    used: set[str] = set()
    for name, rows in sheets:
        base = re.sub(r"[\[\]:*?/\\]", " ", _CONTROL.sub("", name)).strip(" '")[:31] or "Hoja"
        title, number = base, 2
        while title.lower() in used:
            title = f"{base[:27]} {number}"
            number += 1
        used.add(title.lower())
        entries.append((title, rows))
    if not entries:
        raise ValueError("No hay hojas que guardar.")
    numbers = range(1, len(entries) + 1)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", (
            f'{_XML}<Types xmlns="{_PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for n in numbers)
            + "</Types>"
        ))
        book.writestr("_rels/.rels", f'{_XML}<Relationships xmlns="{_PACKAGE}/relationships"><Relationship Id="rId1" Type="{_RELATIONS}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        book.writestr("xl/workbook.xml", (
            f'{_XML}<workbook xmlns="{_MAIN}" xmlns:r="{_RELATIONS}"><sheets>'
            + "".join(f'<sheet name="{escape(title, {chr(34): "&quot;"})}" sheetId="{n}" r:id="rId{n}"/>' for n, (title, _) in zip(numbers, entries))
            + "</sheets></workbook>"
        ))
        book.writestr("xl/_rels/workbook.xml.rels", (
            f'{_XML}<Relationships xmlns="{_PACKAGE}/relationships">'
            + "".join(f'<Relationship Id="rId{n}" Type="{_RELATIONS}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in numbers)
            + f'<Relationship Id="rId{len(entries) + 1}" Type="{_RELATIONS}/styles" Target="styles.xml"/></Relationships>'
        ))
        book.writestr("xl/styles.xml", (
            f'{_XML}<styleSheet xmlns="{_MAIN}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders>'
            '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="3"><xf xfId="0"/><xf xfId="0" fontId="1" applyFont="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
            '<xf xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs></styleSheet>'
        ))
        for number, (_, rows) in zip(numbers, entries):
            book.writestr(f"xl/worksheets/sheet{number}.xml", _sheet(rows))
    return path
