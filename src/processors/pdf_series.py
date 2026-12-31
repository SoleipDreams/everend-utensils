"""Rellenar en serie: una plantilla PDF y una tabla producen un documento por fila.

La plantilla lleva campos de formulario o marcas escritas, como {{nombre}} o «nombre». El texto lo cambia
el motor del editor. Las filas son datos personales: aquí nunca se escriben en avisos ni en errores, que
terminan en el historial. Solo se nombran por su número.
"""

from __future__ import annotations

import base64
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import fitz

from .pdf_edit_script import PDFEditScript
from .pdf_editor_processor import PDFEditorProcessor
from .pdf_processor import PDFProcessor
from .pdf_signature import removal_details
from .table_reader import column_letter, read_table
from ..utils.safe_names import check_pattern, copy_new, fill_pattern, plain, safe_name, unique_name


Progress = Optional[Callable[[int], None]]

_MARK = re.compile(r"\{\{\s*([^{}]{1,80}?)\s*\}\}|«\s*([^«»]{1,80}?)\s*»")
_LABEL = re.compile(r"^[^:]{1,40}:(\s|$)")
_FILLABLE = {"Text", "CheckBox", "ComboBox", "ListBox"}
_YES = {"si", "s", "yes", "y", "x", "1", "true", "verdadero", "ok", "sim", "oui", "ja", "marcado", "checked"}
_CHECK = {"✓", "✔", "☑", "☒", "✗", "✘"}
_NAMES = ("nombre completo", "nombres y apellidos", "apellidos y nombres", "nombre y apellido", "nombre", "nombres", "full name", "name", "participante", "alumno", "cliente", "razon social")
_LISTED = 200
_MESSAGES = {
    "text_shrunk": "el texto no cabía y se escribió con letra más pequeña",
    "text_expanded": "un texto ocupa más líneas o más espacio que en la plantilla",
    "letters_substituted": "la fuente de la plantilla no tiene algunas letras y se usó otra para ellas",
    "font_substituted": "no se pudo reutilizar la fuente de la plantilla y se usó otra parecida",
    "text_not_visible": "un texto no se distingue del fondo",
    "text_not_searchable": "algunas letras se ven bien, pero pueden fallar al buscarlas o copiarlas",
    "complex_script": "conviene revisar el texto, porque su escritura une o reordena las letras",
    "field_cut": "un texto es más largo que su casilla y puede verse cortado",
    "field_option": "un valor no está entre las opciones de su lista y la casilla quedó como en la plantilla",
}


@dataclass
class Slot:
    """Un dato que pide la plantilla. Las marcas y los campos con el mismo nombre reciben el mismo valor."""

    name: str
    kinds: set[str] = field(default_factory=set)
    pages: set[int] = field(default_factory=set)
    count: int = 0
    blocked: int = 0  # Marcas inclinadas o dentro de una anotación, que el motor no puede cambiar.
    aliases: list[str] = field(default_factory=list)

    @property
    def quoted(self) -> bool:
        """«Solo» entre comillas angulares: puede ser una cita y no una marca."""
        return self.kinds == {"quote"}


@dataclass
class _Paragraph:
    page: int
    blocks: list[dict[str, Any]]
    runs: list[dict[str, Any]]
    hits: list[tuple[int, int, str]]
    groups: list[list[int]]  # Tramos que se pueden volver a repartir en líneas entre sí.


class SeriesTemplate:
    """La plantilla analizada una sola vez, lista para recibir cada fila."""

    def __init__(self, path: Path) -> None:
        PDFProcessor._open(path).close()  # Error claro si está protegida o dañada.
        self.path = path
        self.inspection = PDFEditorProcessor().inspect(path)
        self.slots: dict[str, Slot] = {}
        self.paragraphs: list[_Paragraph] = []
        self.unclosed = 0
        self.unsupported = sorted({item["name"] for item in self.inspection["forms"] if item["field_type"] == "RadioButton"})
        for index, page in enumerate(self.inspection["pages"]):
            for number in dict.fromkeys(block["paragraph_id"] for block in page["text_blocks"]):
                self._read_paragraph(index, page, number)
        with fitz.open(str(path)) as document:
            sizes = {widget.xref: (widget.text_fontsize, widget.text_maxlen) for page in document for widget in page.widgets() or []}
        self.fields = [{**item, "font_size": sizes[item["xref"]][0], "max_length": sizes[item["xref"]][1]} for item in self.inspection["forms"] if item["field_type"] in _FILLABLE]
        for item in self.fields:
            slot = self._slot(item["name"], "field", item["page_index"])
            # «formulario[0].pagina[0].Nombre[0]» también es «Nombre».
            slot.aliases.extend(value for value in (re.sub(r"\[\d+\]", "", item["name"]).rpartition(".")[2], item["help"]) if value and value != slot.name)

    def _slot(self, name: str, kind: str, page: int) -> Slot:
        slot = self.slots.setdefault(plain(name) or name, Slot(name))
        slot.kinds.add(kind)
        slot.pages.add(page + 1)
        slot.count += 1
        return slot

    def _read_paragraph(self, index: int, page: dict[str, Any], number: int) -> None:
        blocks = PDFEditScript._paragraph_blocks(page, number)
        runs = PDFEditScript._runs(blocks)
        text = "".join(run["text"] for run in runs)
        hits = []
        for match in _MARK.finditer(text):
            name = " ".join((match[1] or match[2]).split())
            if not plain(name):
                continue
            slot = self._slot(name, "mark" if match[1] else "quote", index)
            if any(block.get("locked_reason") for block in blocks):
                slot.blocked += 1
            else:
                hits.append((match.start(), match.end(), plain(name)))
        self.unclosed += len(re.findall(r"\{\{|\}\}", _MARK.sub("", text)))
        if not hits:
            return
        self._centre_alone(page, blocks)
        self.paragraphs.append(_Paragraph(index, blocks, runs, hits, self._groups(page, blocks, runs)))

    @staticmethod
    def _centre_alone(page: dict[str, Any], blocks: list[dict[str, Any]]) -> None:
        """Un nombre solo en medio de la página está centrado, aunque no haya otra línea con la que compararlo."""
        if blocks[0]["alignment"] != "left" or max(block["origin"][1] for block in blocks) - min(block["origin"][1] for block in blocks) > 1:
            return
        start, end = min(block["bounds"]["x"] for block in blocks), max(block["bounds"]["x"] + block["bounds"]["width"] for block in blocks)
        shared = any(other["paragraph_id"] != blocks[0]["paragraph_id"] and abs(other["bounds"]["x"] - start) < 1 for other in page["text_blocks"])
        if not shared and abs((start + end) / 2 - page["width"] / 2) < 2 and start > page["width"] * 0.12:
            for block in blocks:
                block["alignment"] = "center"

    @staticmethod
    def _groups(page: dict[str, Any], blocks: list[dict[str, Any]], runs: list[dict[str, Any]]) -> list[list[int]]:
        """Separa las líneas que se cortaron a propósito, como «Nombre:» y «DNI:», de las que siguen una frase."""
        lines: dict[int, list[int]] = {}
        for position, run in enumerate(runs):
            lines.setdefault(run["line"], []).append(position)

        def extent(positions: Iterable[int]) -> tuple[float, float]:
            boxes = [blocks[at]["bounds"] for at in positions]
            return min(box["x"] for box in boxes), max(box["x"] + box["width"] for box in boxes)

        def content(positions: list[int]) -> str:
            return "".join(runs[at]["text"] for at in positions).strip()

        inside = extent(range(len(blocks)))[1]
        page_edge = max(block["bounds"]["x"] + block["bounds"]["width"] for block in page["text_blocks"])
        groups: list[list[int]] = []
        previous: Optional[list[int]] = None
        for positions in lines.values():
            text = content(positions)
            if previous is None or not text:
                groups.append(list(positions))
                previous = positions
                continue
            above = content(previous)
            start, end = extent(positions)
            word = (end - start) * (len(_MARK.sub(lambda match: match[0].replace(" ", "_"), text).split()[0]) + 1) / max(1, len(text))
            room = extent(previous)[1] + word
            labelled = bool(_LABEL.match(text)) and (bool(_LABEL.match(above)) or not text[0].islower())
            ended = room < inside or not text[0].islower() and room < page_edge
            if labelled or ended:
                groups.append(list(positions))
            else:
                groups[-1].extend(positions)
            previous = positions
        return groups

    # ------------------------------------------------------------- Una fila
    def fill(self, values: dict[str, str], output: Path, token: Any = None) -> dict[str, Any]:
        """Crea el documento. ``values`` tiene la clave de cada dato que se cambia."""
        objects: list[dict[str, Any]] = []
        warnings: set[str] = set()
        pages = [{"id": page["id"], "kind": "source", "source_index": page["source_index"], "width": page["width"], "height": page["height"], "rotation": page["rotation"]} for page in self.inspection["pages"]]

        def add(page_index: int, kind: str, bounds: dict[str, float], payload: dict[str, Any], style: dict[str, Any]) -> None:
            objects.append({"id": f"fill-{len(objects)}", "page_id": pages[page_index]["id"], "type": kind, "bounds": bounds, "z_index": len(objects), "payload": payload, "style": style})

        script = PDFEditScript()
        for paragraph in self.paragraphs:
            self._fill_paragraph(script, paragraph, values, add)
        for item in self.fields:
            key = plain(item["name"]) or item["name"]
            if key in values:
                self._fill_field(item, values[key], add, warnings)
        result = PDFEditorProcessor().export(self.path, output, {
            "schema_version": 1, "source": {"path": str(self.path), "fingerprint": self.inspection["fingerprint"]}, "pages": pages, "objects": objects,
            "document_operations": {}, "export_options": {"optimize": True, "allow_font_fallback": True, "signatures": "remove"},
        }, cancellation_token=token)
        warnings.update(entry["code"] for entry in result["warning_details"] if entry["code"] != "signatures_removed")
        return {"warnings": sorted(warnings), "removed_signatures": result.get("removed_signatures") or []}

    def _fill_paragraph(self, script: PDFEditScript, paragraph: _Paragraph, values: dict[str, str], add: Callable[..., None]) -> None:
        hits = [hit for hit in paragraph.hits if hit[2] in values]
        if not hits:
            return
        runs, original, blocks = [dict(run) for run in paragraph.runs], paragraph.runs, paragraph.blocks
        # De atrás hacia delante y de una vez: un valor que contenga otra marca no se vuelve a cambiar.
        for start, end, key in reversed(hits):
            offset, inserted = 0, False
            for run, before in zip(runs, original):
                first, last = offset, offset + len(before["text"])
                offset = last
                if last <= start or first >= end:
                    continue
                # Los cambios anteriores están detrás de esta marca, así que sus posiciones siguen valiendo.
                head, value, tail = run["text"][:max(0, start - first)], "" if inserted else " ".join(values[key].split()), run["text"][min(end, last) - first:]
                if not value and head.endswith(" ") and tail.startswith(" "):
                    tail = tail[1:]
                run["text"] = head + value + tail
                inserted = True
        page = self.inspection["pages"][paragraph.page]
        lines: dict[int, list[int]] = {}
        for position, run in enumerate(original):
            lines.setdefault(run["line"], []).append(position)

        def write(positions: list[int]) -> None:
            script._add_text_edit(page, blocks[0]["paragraph_id"], [blocks[at] for at in positions], [runs[at] for at in positions], [original[at] for at in positions], paragraph.page, add)

        for group in paragraph.groups:
            own = [positions for positions in lines.values() if positions[0] in group and any(runs[at]["text"] != original[at]["text"] for at in positions)]
            blank = [positions for positions in own if not "".join(runs[at]["text"] for at in positions).strip()]
            if len(own) == len(blank) or all(positions in blank or script._line_fits(page, blocks, runs, original, positions) for positions in own):
                for positions in own:
                    write(positions)
            else:
                write(group)

    @staticmethod
    def _fill_field(item: dict[str, Any], value: str, add: Callable[..., None], warnings: set[str]) -> None:
        new: Any = value
        if item["field_type"] == "CheckBox":
            new = plain(value) in _YES or value.strip() in _CHECK
        elif item["options"]:
            options = [str(option[0] if isinstance(option, (list, tuple)) else option) for option in item["options"]]
            labels = [str(option[-1] if isinstance(option, (list, tuple)) else option) for option in item["options"]]
            match = next((option for option, label in zip(options, labels) if value and plain(value) in {plain(option), plain(label)}), None)
            if match is None and value:
                warnings.add("field_option")
                return
            new = match or ""
        elif item["field_type"] == "Text" and not item["flags"] & fitz.PDF_TX_FIELD_IS_MULTILINE:
            new = " ".join(value.split())
            size = item.get("font_size") or 0
            if item.get("max_length") and len(new) > item["max_length"] or size and fitz.get_text_length(new, fontsize=size) > item["bounds"]["width"] - 2:
                warnings.add("field_cut")
        add(item["page_index"], "form_field", item["bounds"], {
            "existing": True, "name": item["name"], "help": item["help"], "required": item["required"], "read_only": item["read_only"], "value": new,
        }, {})


class Series:
    """La plantilla, la tabla y las decisiones de la persona, ya comprobadas entre sí."""

    def __init__(self, template: Path, params: dict[str, Any]) -> None:
        table = str(params.get("table") or "").strip()
        if not table:
            raise ValueError("Elige la tabla (.xlsx o .csv) con los datos de cada documento.")
        source = Path(table).expanduser()
        if not source.is_file():
            raise FileNotFoundError(f"No se encontró la tabla: {source}")
        self.path = template
        self.template = SeriesTemplate(template)
        self.table = read_table(source, str(params.get("sheet") or "").strip() or None)
        self._read_columns()
        self._match(params.get("matching") or {})
        self.selected = self._select_rows(str(params.get("rows") or ""))
        self.pattern = self._pattern(params.get("name_pattern"))

    # ------------------------------------------------------------- Columnas
    def _read_columns(self) -> None:
        rows = self.table.rows
        if not rows:
            raise ValueError("La tabla está vacía.")
        wanted = {name for key, slot in self.template.slots.items() for name in (key, *map(plain, slot.aliases))}
        # Encima de la cabecera puede haber un título: se elige la fila que nombra más datos de la plantilla.
        first = next((index for index, (_, cells) in enumerate(rows[:10]) if sum(map(bool, cells)) > 1), 0)
        scores = [len({plain(cell) for cell in cells if cell} & wanted) for _, cells in rows[:10]]
        header = scores.index(max(scores)) if max(scores) else first
        self.header_row, cells = rows[header]
        self.rows = rows[header + 1:]
        width = max(len(cells), *(len(row) for _, row in self.rows), 0) if self.rows else len(cells)
        self.columns: dict[str, int] = {}
        for index in range(width):
            name = " ".join((cells[index] if index < len(cells) else "").split())
            if not name and not any(index < len(row) and row[index] for _, row in self.rows):
                continue
            name = name or f"Columna {column_letter(index)}"
            candidate, number = name, 2
            while plain(candidate) in {plain(other) for other in self.columns}:
                candidate = f"{name} ({number})"
                number += 1
            self.columns[candidate] = index
        if not self.rows:
            raise ValueError("La tabla solo tiene la fila de títulos. Añade una fila por cada documento.")

    def _column(self, name: str) -> Optional[str]:
        return next((column for column in self.columns if plain(column) == plain(name) and plain(name)), None) or (name if name in self.columns else None)

    def _match(self, chosen: Any) -> None:
        """Une cada dato con su columna. "" lo deja en blanco y None no toca lo que tiene la plantilla."""
        if not isinstance(chosen, dict):
            raise ValueError("«matching» debe ser un objeto con cada dato de la plantilla y su columna.")
        self.matching: dict[str, Optional[str]] = {}
        self.undecided: list[str] = []
        requested = {plain(name) or name: value for name, value in chosen.items()}
        unknown = next((name for name in chosen if (plain(name) or name) not in self.template.slots), None)
        if unknown is not None:
            raise ValueError(f"La plantilla no tiene el dato «{unknown}». Tiene: {', '.join(slot.name for slot in self.template.slots.values()) or 'ninguno'}.")
        self.automatic: set[str] = set()
        for key, slot in self.template.slots.items():
            if key in requested:
                value = requested[key]
                if value is None or value == "":
                    self.matching[key] = value
                    continue
                column = self._column(str(value))
                if column is None:
                    raise ValueError(f"La tabla no tiene la columna «{value}». Tiene: {', '.join(self.columns)}.")
                self.matching[key] = column
                continue
            column = next((found for name in (slot.name, *slot.aliases) if (found := self._column(name))), None)
            self.matching[key] = column
            if column:
                self.automatic.add(key)
            elif "mark" in slot.kinds:
                self.undecided.append(key)

    def _select_rows(self, spec: str) -> list[tuple[int, list[str]]]:
        if not spec.strip():
            return self.rows
        wanted: set[int] = set()
        last = self.rows[-1][0]
        for part in spec.split(","):
            match = re.fullmatch(r"\s*(\d{1,7})\s*(-\s*(\d{1,7})?)?\s*", part)
            if not match or match[3] and int(match[3]) < int(match[1]):
                raise ValueError("Escribe las filas con su número en la tabla, por ejemplo «2-10, 15».")
            wanted.update(range(int(match[1]), min(last, int(match[3] or last) if match[2] else int(match[1])) + 1))
        selected = [row for row in self.rows if row[0] in wanted]
        if not selected:
            raise ValueError(f"No hay datos en las filas indicadas. La tabla tiene datos entre las filas {self.rows[0][0]} y {last}.")
        return selected

    # -------------------------------------------------------------- Valores
    def cell(self, row: tuple[int, list[str]], column: str) -> str:
        index = self.columns[column]
        return row[1][index] if index < len(row[1]) else ""

    def values(self, row: tuple[int, list[str]]) -> dict[str, str]:
        return {key: self.cell(row, column) if column else "" for key, column in self.matching.items() if column is not None and self.template.slots[key].count > self.template.slots[key].blocked}

    def empty_cells(self) -> list[dict[str, Any]]:
        used = list(dict.fromkeys(column for column in self.matching.values() if column))
        return [
            {"row": row[0], "column": column, "reason": "error" if (row[0], self.columns[column]) in self.table.broken else "empty"}
            for row in self.selected for column in used if not self.cell(row, column)
        ]

    # -------------------------------------------------------------- Nombres
    def _pattern(self, requested: Any) -> str:
        pieces = [*self.columns, *(name for name in ("plantilla", "template", "fila", "row") if self._column(name) is None)]
        if str(requested or "").strip():
            return check_pattern(requested, pieces)
        used = [column for column in self.matching.values() if column]
        for candidates in (used, self.columns):
            column = next((found for name in _NAMES for found in candidates if plain(found) == plain(name)), None)
            if column:
                break
        column = column or next(iter(used), None)
        # Un título con llaves no se puede escribir dentro del patrón.
        return "{plantilla} {" + (column if column and not set(column) & set("{}") else "fila") + "}"

    def names(self) -> dict[int, str]:
        """Nombre sin extensión de cada documento, sin repetir ninguno."""
        taken: set[str] = set()
        result = {}
        for row in self.selected:
            pieces = {"plantilla": self.path.stem, "template": self.path.stem, "fila": str(row[0]), "row": str(row[0]), **{column: self.cell(row, column) for column in self.columns}}
            name = safe_name(fill_pattern(self.pattern, pieces)) or safe_name(f"{self.path.stem} {row[0]}")
            result[row[0]] = unique_name(name, taken)
        return result

    def require_ready(self) -> None:
        if not self.template.slots:
            raise ValueError(NO_MARKS)
        if self.undecided:
            names = ", ".join(self.template.slots[key].name for key in self.undecided)
            raise ValueError(f"No hay una columna para: {names}. Indica en «matching» su columna, o \"\" para dejarlo en blanco.")
        if not any(column for column in self.matching.values()):
            raise ValueError("Ningún dato de la plantilla está unido a una columna de la tabla.")


NO_MARKS = "La plantilla no tiene campos de formulario ni marcas como {{nombre}}. Si está escaneada, no se pueden leer sus marcas."


def plan_series(files: list[Path], params: dict[str, Any], report: Callable[[int], None], token: Any) -> dict[str, Any]:
    series = Series(files[0], params)
    report(40)
    token.raise_if_cancelled()
    template = series.template
    private = bool(params.get("preview_only"))  # Esta propuesta sí se guarda en el historial.
    empty = series.empty_cells()
    slots = []
    for key, slot in template.slots.items():
        column = series.matching[key]
        slots.append({
            "name": slot.name, "kind": "field" if slot.kinds == {"field"} else "mark", "pages": sorted(slot.pages), "column": column, "automatic": key in series.automatic,
            "status": "blocked" if slot.blocked == slot.count else "matched" if column else "missing" if key in series.undecided else "blank" if column == "" else "unchanged",
            "quoted": slot.quoted,
        })
    names = series.names()
    used = set(series.matching.values())
    notes = []
    if not template.slots:
        notes.append({"code": "no_marks", "message": NO_MARKS})
    if template.unclosed:
        notes.append({"code": "unclosed", "message": "Hay llaves {{ o }} sueltas en la plantilla. Una marca mal cerrada no se rellena."})
    if any(slot.blocked for slot in template.slots.values()):
        notes.append({"code": "blocked", "message": "Hay marcas inclinadas o dentro de una anotación que no se pueden rellenar."})
    if template.unsupported:
        notes.append({"code": "radio", "message": "Los botones de opción no se rellenan y quedan como en la plantilla.", "fields": template.unsupported})
    if template.inspection["has_xfa"]:
        notes.append({"code": "xfa", "message": "El formulario usa un formato antiguo (XFA). Algunos programas pueden mostrar los datos de otra manera."})
    if template.inspection["signatures"]:
        notes.append({"code": "signed", "message": "La plantilla tiene firmas. Los documentos se crean sin ellas."})
    ready = bool(template.slots) and not series.undecided and any(used - {""})
    plan: dict[str, Any] = {
        "ready": ready, "marks": slots, "missing": [template.slots[key].name for key in series.undecided],
        "columns": list(series.columns), "unused_columns": [column for column in series.columns if column not in used],
        "sheets": series.table.sheets, "sheet": series.table.sheet, "header_row": series.header_row,
        "documents": len(series.selected), "row_numbers": [row[0] for row in series.selected[:_LISTED]],
        "empty_cells": empty[:_LISTED], "empty_count": len(empty), "name_pattern": series.pattern, "notes": notes,
    }
    if private:
        plan["next_step"] = "Muestra a la persona qué columna irá en cada dato, lo que falta y las celdas vacías. Con rows puedes crear antes un solo documento de prueba."
        report(100)
        return plan
    plan["names"] = [{"row": row, "name": f"{name}.pdf"} for row, name in list(names.items())[:_LISTED]]
    if ready:
        wanted = int(params.get("preview_row") or 0)
        row = next((item for item in series.selected if item[0] == wanted), series.selected[0])
        plan["preview"] = {"row": row[0], **_preview(series, row, token)}
    report(100)
    return plan


def _preview(series: Series, row: tuple[int, list[str]], token: Any) -> dict[str, Any]:
    """Imagen de las primeras páginas que cambian, hecha con el documento de verdad."""
    with tempfile.TemporaryDirectory(prefix="everend-series-") as workspace:
        output = Path(workspace) / "vista.pdf"
        try:
            details = series.template.fill(series.values(row), output, token)
        except Exception as exc:  # noqa: BLE001 - la persona ve el motivo junto a la fila
            token.raise_if_cancelled()
            code, message = _reason(exc)
            return {"error": {"code": code, "message": message}, "pictures": [], "warnings": []}
        changed = sorted({page for key, slot in series.template.slots.items() if series.matching[key] is not None for page in slot.pages})[:3]
        pictures = []
        with fitz.open(str(output)) as document:
            for number in changed:
                page = document[number - 1]
                zoom = min(2.0, 1100 / max(page.rect.width, page.rect.height, 1))
                pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                pictures.append({"page": number, "width": pixmap.width, "height": pixmap.height, "data_uri": "data:image/png;base64," + base64.b64encode(pixmap.tobytes("png")).decode("ascii")})
        return {"pictures": pictures, "warnings": [{"code": code, "message": _MESSAGES.get(code, "conviene revisar el resultado")} for code in details["warnings"]]}


def _reason(error: Exception) -> tuple[str, str]:
    """Código y motivo de un fallo sin el texto de la fila, que algunos mensajes del motor citan."""
    if "no cabe" in str(error):
        return "no_fit", "Un texto no cabe en su sitio ni con letra más pequeña. Deja más espacio en la plantilla o acorta el dato."
    if "no contiene estos caracteres" in str(error) or "tampoco contiene" in str(error):
        return "letters", "Ninguna fuente disponible tiene algunas letras de esta fila."
    if isinstance(error, OSError):
        return "save", f"No se pudo guardar el documento: {error.strerror or 'revisa el espacio y los permisos'}."
    return "failed", "No se pudo rellenar la plantilla con esta fila."


def run_series(template: Path, params: dict[str, Any], choose_folder: Callable[[], Path], report: Callable[[int], None], status: Callable[[str], None], token: Any) -> tuple[list[Path], dict[str, Any]]:
    """Crea los documentos. Nada llega a la carpeta de resultados hasta que todos están listos."""
    series = Series(template, params)
    series.require_ready()
    names = series.names()
    items: list[dict[str, Any]] = []
    warnings: dict[str, list[int]] = {}
    removed: list[dict[str, Any]] = []
    done: list[tuple[int, Path]] = []
    total = len(series.selected)
    with tempfile.TemporaryDirectory(prefix="everend-series-") as workspace:
        for position, row in enumerate(series.selected):
            token.raise_if_cancelled()
            status(f"Documento {position + 1} de {total} (fila {row[0]})")
            item: dict[str, Any] = {"input": f"Fila {row[0]}", "row": row[0], "status": "completed", "output_files": [], "error": None}
            target = Path(workspace) / f"{row[0]}.pdf"
            try:
                details = series.template.fill(series.values(row), target, token)
                for code in details["warnings"]:
                    warnings.setdefault(code, []).append(row[0])
                removed = removed or details["removed_signatures"]
                done.append((row[0], target))
            except Exception as exc:  # noqa: BLE001 - las demás filas continúan
                token.raise_if_cancelled()
                code, message = _reason(exc)
                item.update(status="failed", code=code, error=message)
            items.append(item)
            report(int(95 * (position + 1) / total))
        if not done:
            raise RuntimeError("No se pudo crear ningún documento. " + items[0]["error"])
        folder = choose_folder()
        outputs = _join(series, done, folder, token) if params.get("join") else []
        if not outputs:
            by_row = {item["row"]: item for item in items}
            for number, path in done:
                output = copy_new(path, folder, _fitting(folder, names[number]), ".pdf")
                by_row[number]["output_files"] = [str(output)]
                outputs.append(output)
    empty = series.empty_cells()
    messages = [f"{_rows(rows)}: {_MESSAGES.get(code, 'conviene revisar el resultado')}." for code, rows in warnings.items()]
    if empty:
        messages.append(f"{_rows(sorted({entry['row'] for entry in empty}))}: hay celdas vacías o sin valor, y ese dato quedó en blanco.")
    # La aplicación traduce los avisos por su código; ``warnings`` es para MCP y la línea de comandos.
    notices = [{"code": code, "rows": rows} for code, rows in warnings.items()] + ([{"code": "empty", "rows": sorted({entry["row"] for entry in empty})}] if empty else [])
    failed = sum(item["status"] == "failed" for item in items)
    return outputs, {
        **removal_details(removed), "warnings": [*messages, *(removal_details(removed).get("warnings") or [])],
        "notices": notices, "items": items, "failed_count": failed, "completed_count": total - failed, "documents": len(done),
    }


def _rows(numbers: list[int]) -> str:
    shown = ", ".join(map(str, numbers[:8]))
    return f"Fila {shown}" if len(numbers) == 1 else f"Filas {shown}" + (f" y {len(numbers) - 8} más" if len(numbers) > 8 else "")


def _fitting(folder: Path, name: str) -> str:
    """Windows limita la ruta completa a 260 caracteres."""
    return safe_name(name, max(20, min(120, 245 - len(str(folder)))))


def _join(series: Series, done: list[tuple[int, Path]], folder: Path, token: Any) -> list[Path]:
    joined = done[0][1].with_name("unido.pdf")
    with fitz.open() as result:
        for _, path in done:
            token.raise_if_cancelled()
            with fitz.open(str(path)) as document:
                # Los campos se llaman igual en cada documento: unidos, todos mostrarían el mismo valor.
                if series.template.inspection["forms"]:
                    document.bake(annots=False, widgets=True)
                result.insert_pdf(document)
        result.save(str(joined), garbage=4, deflate=True, use_objstms=1)
    return [copy_new(joined, folder, _fitting(folder, safe_name(f"{series.path.stem} en serie")), ".pdf")]
