"""Ediciones declarativas de PDF para agentes y automatizaciones.

Traduce una lista de instrucciones sencillas (buscar y reemplazar, censurar,
rellenar un formulario…) al manifiesto que ya materializa ``PDFEditorProcessor``.
Los números de página empiezan en 1 y siempre se refieren al documento original.
Las coordenadas son puntos PDF medidos desde la esquina superior izquierda.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional

import fitz

from .pdf_editor_processor import PDFEditorProcessor
from .pdf_processor import PDFProcessor
from .pdf_signature import empty_signature_fields, inspect_signatures
from .pdf_text_edit import make_warning
from .pdf_text_fonts import LIGATURES


_TEXT = {"type": "string", "minLength": 1}
_NUMBER = {"type": "number"}
_SIZE = {"type": "number", "minimum": 1}
_PAGE = {"type": "integer", "minimum": 1, "description": "Página del documento original; empieza en 1."}
_PAGES = {"type": "string", "description": "Páginas originales, por ejemplo «1-3,5». Si se omite, se usan todas."}
_COLOR = {"type": "string", "description": "Color hexadecimal, por ejemplo #cc0000."}
_AREA = {"page": _PAGE, "x": _NUMBER, "y": _NUMBER, "width": _SIZE, "height": _SIZE}
_LISTED_IMAGES = 50
_IMAGE = {"type": "string", "minLength": 1, "description": "Identificador de la imagen en su página, por ejemplo image-d0."}
_ALL = {"type": "boolean", "default": False, "description": "Aplica el cambio a todas las apariciones de esa imagen en el documento."}

# acción -> (descripción, campos, grupos de campos obligatorios: basta con cumplir uno)
ACTIONS: dict[str, tuple[str, dict[str, Any], tuple[tuple[str, ...], ...]]] = {
    "replace_text": (
        "Reemplaza texto conservando fuente, tamaño y color. El texto debe caber en su párrafo.",
        {"find": _TEXT, "replace": {"type": "string"}, "pages": _PAGES, "match_case": {"type": "boolean", "default": True}},
        (("find", "replace"),),
    ),
    "add_text": (
        "Escribe un texto nuevo dentro de un cuadro.",
        {**_AREA, "text": _TEXT, "font_size": {"type": "number", "minimum": 4, "default": 12}, "color": _COLOR,
         "align": {"type": "string", "enum": ["left", "center", "right"], "default": "left"}},
        (("page", "x", "y", "text"),),
    ),
    "highlight": ("Resalta cada aparición de un texto.", {"find": _TEXT, "pages": _PAGES, "color": _COLOR}, (("find",),)),
    "underline": ("Subraya cada aparición de un texto.", {"find": _TEXT, "pages": _PAGES, "color": _COLOR}, (("find",),)),
    "strikeout": ("Tacha cada aparición de un texto.", {"find": _TEXT, "pages": _PAGES, "color": _COLOR}, (("find",),)),
    "redact": (
        "Elimina de forma permanente un texto buscado o todo lo que haya en un área, y la cubre.",
        {"find": _TEXT, "pages": _PAGES, **_AREA, "color": _COLOR},
        (("find",), ("page", "x", "y", "width", "height")),
    ),
    "add_image": (
        "Inserta una imagen, por ejemplo un logotipo.",
        {**_AREA, "image_path": {**_TEXT, "description": "Ruta absoluta de la imagen, también en una carpeta aprobada."}},
        (("page", "x", "y", "width", "height", "image_path"),),
    ),
    "edit_image": (
        "Cambia una imagen existente en su sitio. Consulta su identificador con inspect_pdf. "
        "x, y, width y height la mueven o cambian de tamaño; el resto se aplica sobre su lugar actual.",
        {**_AREA, "image": _IMAGE, "all": _ALL,
         "rotate": {"type": "number", "description": "Grados en sentido horario."},
         "flip": {"type": "string", "enum": ["horizontal", "vertical", "both"]},
         "opacity": {"type": "number", "minimum": 0, "maximum": 1},
         "crop": {"type": "object", "description": "Parte que se elimina de cada lado (left, top, right, bottom), de 0 a 1 respecto a la imagen completa."}},
        tuple(("page", "image", change) for change in ("x", "y", "width", "height", "rotate", "flip", "opacity", "crop")),
    ),
    "replace_image": (
        "Sustituye una imagen existente por un archivo, en el mismo lugar y capa. fit la muestra entera, fill llena el hueco recortando lo que sobra y stretch la deforma.",
        {"page": _PAGE, "image": _IMAGE, "all": _ALL, "image_path": {**_TEXT, "description": "Ruta absoluta de la imagen, también en una carpeta aprobada."},
         "fit": {"type": "string", "enum": ["fit", "fill", "stretch"], "default": "fit"}},
        (("page", "image", "image_path"),),
    ),
    "delete_image": ("Elimina una imagen existente.", {"page": _PAGE, "image": _IMAGE, "all": _ALL}, (("page", "image"),)),
    "add_note": ("Añade un comentario emergente.", {"page": _PAGE, "x": _NUMBER, "y": _NUMBER, "text": _TEXT}, (("page", "x", "y", "text"),)),
    "add_link": (
        "Convierte un texto o un área en un enlace web.",
        {"find": _TEXT, "pages": _PAGES, **_AREA, "url": _TEXT},
        (("find", "url"), ("page", "x", "y", "width", "height", "url")),
    ),
    "fill_form": (
        "Rellena campos existentes. Consulta sus nombres con inspect_pdf.",
        {"fields": {"type": "object", "description": "Pares nombre del campo: valor. Usa true o false en las casillas."}},
        (("fields",),),
    ),
    "add_signature_field": (
        "Prepara un campo de firma vacío. No firma: una persona lo hace después, con su certificado, desde la aplicación.",
        {**_AREA, "name": {**_TEXT, "description": "Nombre del campo, por ejemplo firma_cliente."}},
        (("page", "x", "y", "width", "height"),),
    ),
    "rotate_pages": ("Gira páginas en sentido horario.", {"pages": _PAGES, "degrees": {"type": "integer", "enum": [90, 180, 270]}}, (("degrees",),)),
    "delete_pages": ("Elimina páginas.", {"pages": _PAGES}, (("pages",),)),
    "arrange_pages": (
        "Conserva solo las páginas indicadas y en ese orden.",
        {"order": {"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 1}},
        (("order",),),
    ),
    "bookmarks": (
        "Reemplaza los marcadores (índice de navegación) del PDF. Las páginas que elimines pierden los suyos.",
        {"items": {"type": "array", "description": "Marcadores en orden. level 1 es el nivel superior.", "items": {
            "type": "object", "properties": {"title": _TEXT, "page": _PAGE, "level": {"type": "integer", "minimum": 1, "default": 1}},
            "required": ["title", "page"], "additionalProperties": False}}},
        (("items",),),
    ),
    "document": (
        "Aplica marca de agua, encabezado, pie, numeración o metadatos a todo el documento.",
        {"watermark": _TEXT, "header": _TEXT, "footer": _TEXT, "page_numbers": {"type": "boolean"},
         "title": {"type": "string"}, "author": {"type": "string"}, "subject": {"type": "string"}},
        (("watermark",), ("header",), ("footer",), ("page_numbers",), ("title",), ("author",), ("subject",)),
    ),
}

_KINDS: dict[str, Callable[[Any], bool]] = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "object": lambda value: isinstance(value, dict) and bool(value),
    "array": lambda value: isinstance(value, list) and bool(value),
}


# Arial y otras fuentes comparten el dibujo de estos guiones, y el PDF devuelve cualquiera de ellos.
_HYPHENS = "\u00ad\u2010\u2011-"
_ANY_HYPHEN = re.compile(f"[{_HYPHENS}]")


def find_areas(page: fitz.Page, text: str) -> list[fitz.Rect]:
    """Dónde aparece un texto, sin distinguir los guiones que se ven iguales."""
    areas: list[fitz.Rect] = []
    for option in dict.fromkeys([text, *(_ANY_HYPHEN.sub(hyphen, text) for hyphen in _HYPHENS)]):
        areas.extend(area for area in page.search_for(option) if area not in areas)
    return areas


def edits_schema() -> dict[str, Any]:
    """Esquema JSON plano: una sola forma de objeto, compatible con cualquier cliente."""
    properties: dict[str, Any] = {"action": {"type": "string", "enum": list(ACTIONS)}}
    for _, fields, _ in ACTIONS.values():
        for name, schema in fields.items():
            properties.setdefault(name, schema)
    summary = " ".join(
        f"{name}: {description} Campos: {' o bien '.join('+'.join(group) for group in groups)}."
        for name, (description, _, groups) in ACTIONS.items()
    )
    return {
        "type": "array",
        "minItems": 1,
        "description": "Ediciones que se aplican a una copia. Las páginas se numeran según el original y las "
        "coordenadas son puntos desde la esquina superior izquierda. " + summary,
        "items": {"type": "object", "properties": properties, "required": ["action"], "additionalProperties": False},
    }


class PDFEditScript:
    """Valida, compila y aplica una lista de ediciones."""

    @staticmethod
    def validate(edits: Any) -> None:
        if not isinstance(edits, list) or not edits:
            raise ValueError("Indica al menos una edición en «edits».")
        for number, edit in enumerate(edits, start=1):
            where = f"Edición {number}"
            if not isinstance(edit, dict) or edit.get("action") not in ACTIONS:
                raise ValueError(f"{where}: «action» debe ser una de estas opciones: {', '.join(ACTIONS)}.")
            action = edit["action"]
            _, fields, groups = ACTIONS[action]
            unknown = set(edit) - set(fields) - {"action"}
            if unknown:
                raise ValueError(f"{where} ({action}): campo no reconocido «{sorted(unknown)[0]}». Admite: {', '.join(fields)}.")
            if not any(all(name in edit for name in group) for group in groups):
                raise ValueError(f"{where} ({action}): faltan campos. Necesita {' o bien '.join(' + '.join(group) for group in groups)}.")
            for name, value in edit.items():
                if name == "action":
                    continue
                schema = fields[name]
                if not _KINDS[schema["type"]](value):
                    raise ValueError(f"{where} ({action}): «{name}» debe ser de tipo {schema['type']} y no estar vacío.")
                if "enum" in schema and value not in schema["enum"]:
                    raise ValueError(f"{where} ({action}): «{name}» admite {', '.join(map(str, schema['enum']))}.")
                if schema["type"] == "string" and len(value.strip()) < schema.get("minLength", 0):
                    raise ValueError(f"{where} ({action}): «{name}» no puede estar vacío.")
                if schema["type"] in {"integer", "number"} and value < schema.get("minimum", value):
                    raise ValueError(f"{where} ({action}): «{name}» debe ser {schema['minimum']} o más.")
                if schema["type"] == "number" and value > schema.get("maximum", value):
                    raise ValueError(f"{where} ({action}): «{name}» debe ser {schema['maximum']} o menos.")
                if name == "items":
                    previous = 0
                    for entry in value:
                        level = entry.get("level", 1) if isinstance(entry, dict) else 0
                        if not isinstance(entry, dict) or set(entry) - {"title", "page", "level"} or not str(entry.get("title") or "").strip() or not _KINDS["integer"](entry.get("page")) or entry["page"] < 1 or not _KINDS["integer"](level):
                            raise ValueError(f"{where} ({action}): cada marcador necesita «title» y «page», y admite «level».")
                        if not 1 <= level <= previous + 1:
                            raise ValueError(f"{where} ({action}): «{entry['title']}» salta niveles. El primero es 1 y cada uno puede bajar solo un nivel.")
                        previous = level
                if name == "color" and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    raise ValueError(f"{where} ({action}): «color» debe tener el formato #rrggbb.")

    @staticmethod
    def image_paths(edits: Any) -> list[str]:
        """Archivos adicionales que leerán las ediciones; el llamador comprueba sus permisos."""
        return [str(edit["image_path"]) for edit in edits if isinstance(edit, dict) and edit.get("image_path")] if isinstance(edits, list) else []

    def apply(
        self,
        source: Path,
        output: Path,
        edits: list[dict[str, Any]],
        progress_callback: Optional[Callable[[int], None]] = None,
        cancellation_token: Any = None,
    ) -> dict[str, Any]:
        self.validate(edits)
        numbered = list(enumerate(edits, start=1))
        redactions = [entry for entry in numbered if entry[1]["action"] == "redact"]
        others = [entry for entry in numbered if entry[1]["action"] != "redact"]
        report: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        removed: list[dict[str, Any]] = []
        PDFProcessor._open(source).close()  # error claro si está protegido

        # La censura va primero y en su propio archivo: así ninguna otra edición
        # puede volver a escribir un texto que se pidió eliminar.
        with tempfile.TemporaryDirectory(prefix="everend-edit-") as workspace:
            current = source
            self._source = source
            for position, stage in enumerate((redactions, others)):
                if not stage:
                    continue
                target = output if position == 1 or not others else Path(workspace) / source.name
                manifest = self._compile(current, stage, report, warnings)
                result = PDFEditorProcessor().export(current, target, manifest, progress_callback=progress_callback, cancellation_token=cancellation_token)
                removed.extend(result.get("removed_signatures") or [])
                for warning in result.get("warning_details", []):
                    # El motor numera las páginas del resultado; aquí siempre se habla del original.
                    page = manifest["pages"][warning["page"] - 1]["source_index"] + 1 if warning.get("page") else None
                    warnings.append({**warning, "page": page})
                if position == 0:
                    self._verify_redactions(target, stage, warnings)
                current = target
        return {
            "edits": sorted(report, key=lambda item: item["edit"]),
            "warnings": [f"Página {item['page']}: {item['message']}" if item["page"] else item["message"] for item in warnings],
            "warning_details": warnings,
            **({"removed_signatures": removed} if removed else {}),
        }

    @staticmethod
    def _verify_redactions(path: Path, stage: list[tuple[int, dict[str, Any]]], warnings: list[dict[str, Any]]) -> None:
        with fitz.open(str(path)) as document:
            hidden = " ".join([*(str(value or "") for value in (document.metadata or {}).values()), *(str(entry[1]) for entry in document.get_toc())]).casefold()
            for number, edit in stage:
                if "find" not in edit:
                    continue
                pages = PDFEditScript._pages(edit, document.page_count)
                if any(find_areas(document[index], edit["find"]) for index in pages):
                    raise RuntimeError(f"Edición {number} (redact): el texto sigue presente tras la censura. No se generó un resultado seguro.")
                if edit["find"].casefold() in hidden:
                    warnings.append(make_warning(None, None, "text_in_metadata", f"Edición {number} (redact): el texto también aparece en los metadatos o marcadores del PDF.", edit=number))

    @staticmethod
    def _pages(edit: dict[str, Any], total: int) -> list[int]:
        spec = str(edit.get("pages") or "").strip()
        if not spec or spec.lower() == "all":
            return list(range(total))
        return sorted({index for group in PDFProcessor.parse_page_ranges(spec, total) for index in group})

    def _compile(
        self,
        source: Path,
        stage: list[tuple[int, dict[str, Any]]],
        report: list[dict[str, Any]],
        warnings: list[dict[str, Any]],
    ) -> dict[str, Any]:
        inspection = PDFEditorProcessor().inspect(source)
        total = inspection["page_count"]
        pages = [{"id": page["id"], "kind": "source", "source_index": page["source_index"], "width": page["width"], "height": page["height"], "rotation": page["rotation"]} for page in inspection["pages"]]
        order = list(range(total))
        objects: list[dict[str, Any]] = []
        operations: dict[str, Any] = {}
        paragraphs: dict[tuple[int, int], list[dict[str, Any]]] = {}
        form_values: dict[str, Any] = {}

        def add(page_index: int, kind: str, bounds: dict[str, float], payload: dict[str, Any], style: dict[str, Any]) -> None:
            objects.append({"id": f"edit-{len(objects)}", "page_id": pages[page_index]["id"], "type": kind, "bounds": bounds, "z_index": len(objects), "payload": payload, "style": style})

        with fitz.open(str(source)) as document:
            for number, edit in stage:
                action = edit["action"]
                where = f"Edición {number} ({action})"
                if edit.get("page", 1) > total:
                    raise ValueError(f"{where}: la página {edit['page']} no existe; el PDF tiene {total}.")
                try:
                    targets = self._pages(edit, total)
                except ValueError as exc:
                    raise ValueError(f"{where}: {exc}") from exc
                matches, blocked = 1, False

                if action == "replace_text":
                    matches = 0
                    for index in targets:
                        found, locked = self._replace(inspection["pages"][index], index, edit, paragraphs)
                        matches += found
                        if locked:
                            warnings.append(make_warning(index + 1, None, "text_locked", f"{where}: no se cambió «{edit['find']}» en {len(locked)} {'lugar' if len(locked) == 1 else 'lugares'}, porque {locked[0]}.", edit=number, matches=len(locked)))
                            blocked = True
                elif action in {"highlight", "underline", "strikeout", "redact", "add_link"}:
                    kind = {"redact": "redaction", "add_link": "link"}.get(action, action)
                    if "find" in edit:
                        areas = [(index, rect) for index in targets for rect in find_areas(document[index], edit["find"])]
                    else:
                        areas = [(edit["page"] - 1, fitz.Rect(edit["x"], edit["y"], edit["x"] + edit["width"], edit["y"] + edit["height"]))]
                    matches = len(areas)
                    if action == "redact" and not matches:
                        raise ValueError(f"{where}: no se encontró «{edit['find']}». Si el PDF está escaneado, censura por área.")
                    default = {"highlight": "#ffe066", "redact": "#000000"}.get(action, "#cc0000")
                    color = edit.get("color", default)
                    for index, rect in areas:
                        # El cuadro de búsqueda invade el interlineado; se ajusta para no borrar líneas vecinas.
                        inset = rect.height * 0.12 if action == "redact" and "find" in edit else 0
                        bounds = {"x": rect.x0, "y": rect.y0 + inset, "width": rect.width, "height": rect.height - 2 * inset}
                        add(index, kind, bounds, {"url": edit.get("url", "")}, {"color": color, "fill": color, "opacity": 1})
                elif action == "add_text":
                    page = pages[edit["page"] - 1]
                    size = float(edit.get("font_size", 12))
                    width = float(edit.get("width", max(size, page["width"] - edit["x"] - 24)))
                    lines = sum(max(1, -(-int(fitz.get_text_length(line, fontsize=size) + 1) // max(1, int(width * 0.9)))) for line in edit["text"].split("\n"))
                    height = float(edit.get("height", lines * size * 1.5 + size))
                    add(edit["page"] - 1, "text", {"x": edit["x"], "y": edit["y"], "width": width, "height": height}, {"text": edit["text"]},
                        {"font_size": size, "color": edit.get("color", "#000000"), "align": edit.get("align", "left")})
                elif action == "add_image":
                    add(edit["page"] - 1, "image", {key: edit[key] for key in ("x", "y", "width", "height")}, {"path": edit["image_path"], "keep_proportion": True}, {})
                elif action in {"edit_image", "replace_image", "delete_image"}:
                    image = self._image(source, inspection, edit, where)
                    matches = image["occurrences"] if edit.get("all") else 1
                    payload = {"image_id": image["id"], "original_bounds": image["bounds"], "scope": "all" if edit.get("all") else "one"}
                    if action == "delete_image":
                        payload["action"] = "delete"
                    elif action == "replace_image":
                        payload.update(action="replace", path=edit["image_path"], fit=edit.get("fit", "fit"))
                    else:
                        payload.update({key: edit[key] for key in ("opacity", "crop") if key in edit}, action="move",
                                       flip_x=edit.get("flip") in {"horizontal", "both"}, flip_y=edit.get("flip") in {"vertical", "both"})
                    add(edit["page"] - 1, "edit_image", {key: edit.get(key, image["bounds"][key]) for key in ("x", "y", "width", "height")}, payload, {})
                    objects[-1]["rotation"] = edit.get("rotate", 0)
                elif action == "add_note":
                    add(edit["page"] - 1, "note", {"x": edit["x"], "y": edit["y"], "width": 20, "height": 20}, {"text": edit["text"]}, {})
                elif action == "add_signature_field":
                    name = edit.get("name", "").strip() or f"firma_{number}"
                    if name in {field["name"] for field in inspection["forms"]} | {item["payload"].get("name") for item in objects}:
                        raise ValueError(f"{where}: ya existe un campo llamado «{name}».")
                    add(edit["page"] - 1, "form_field", {key: edit[key] for key in ("x", "y", "width", "height")}, {"name": name, "field_type": "signature"}, {})
                elif action == "fill_form":
                    form_values.update(edit["fields"])
                    matches = len(edit["fields"])
                elif action == "rotate_pages":
                    for index in targets:
                        pages[index]["rotation"] = (pages[index]["rotation"] + edit["degrees"]) % 360
                    matches = len(targets)
                elif action == "delete_pages":
                    matches = len(targets)
                    order = [index for index in order if index not in targets]
                elif action == "arrange_pages":
                    requested = [page - 1 for page in edit["order"]]
                    if len(set(requested)) != len(requested) or max(requested) >= total:
                        raise ValueError(f"{where}: usa cada página una sola vez, entre 1 y {total}.")
                    order = [index for index in requested if index in order]
                    matches = len(order)
                elif action == "bookmarks":
                    missing = next((item["page"] for item in edit["items"] if item["page"] > total), None)
                    if missing:
                        raise ValueError(f"{where}: la página {missing} no existe; el PDF tiene {total}.")
                    operations["bookmarks"] = [{"title": item["title"].strip(), "page_id": pages[item["page"] - 1]["id"], "level": item.get("level", 1)} for item in edit["items"]]
                    matches = len(edit["items"])
                elif action == "document":
                    operations.update({key: edit[key] for key in ("watermark", "header", "footer", "page_numbers") if key in edit})
                    operations.setdefault("metadata", {}).update({key: edit[key] for key in ("title", "author", "subject") if key in edit})
                report.append({"edit": number, "action": action, "matches": matches})
                if not matches and not blocked:
                    warnings.append(make_warning(None, None, "not_found", f"{where}: no se encontró «{edit.get('find', '')}» y no cambió nada.", edit=number))

        if not order:
            raise ValueError("Las ediciones eliminarían todas las páginas del PDF.")
        self._add_form_values(inspection["forms"], form_values, add)
        for (index, paragraph), runs in paragraphs.items():
            self._add_paragraph(inspection["pages"][index], paragraph, runs, index, add)
        return {
            "schema_version": 1,
            "source": {"path": str(source), "fingerprint": inspection["fingerprint"]},
            "pages": [pages[index] for index in order],
            "objects": objects,
            "document_operations": operations,
            # Nadie puede elegir aquí: las firmas que se invalidan se quitan de la copia y se informa de quién eran.
            "export_options": {"optimize": True, "allow_font_fallback": True, "signatures": "remove"},
        }

    def _image(self, source: Path, inspection: dict[str, Any], edit: dict[str, Any], where: str) -> dict[str, Any]:
        # Los identificadores son los del original, aunque una censura previa haya reescrito la página.
        original = inspection if source == self._source else PDFEditorProcessor().inspect(self._source)
        images = original["pages"][edit["page"] - 1]["image_blocks"]
        found = next((image for image in images if image["id"] == edit["image"]), None)
        if found is None:
            raise ValueError(f"{where}: la página {edit['page']} no tiene la imagen «{edit['image']}». Disponibles: {', '.join(image['id'] for image in images[:20]) or 'ninguna'}.")
        return found

    @staticmethod
    def _add_form_values(forms: list[dict[str, Any]], values: dict[str, Any], add: Callable[..., None]) -> None:
        names = {field["name"] for field in forms}
        unknown = sorted(set(values) - names)
        if unknown:
            raise ValueError(f"No existe el campo de formulario «{unknown[0]}». Disponibles: {', '.join(sorted(names)) or 'ninguno'}.")
        for field in forms:
            if field["name"] not in values:
                continue
            value = values[field["name"]]
            if field["options"] and value not in [option[0] if isinstance(option, (list, tuple)) else option for option in field["options"]]:
                raise ValueError(f"El campo «{field['name']}» admite: {', '.join(map(str, field['options']))}.")
            add(field["page_index"], "form_field", field["bounds"], {
                "existing": True, "name": field["name"], "help": field["help"], "required": field["required"], "read_only": field["read_only"],
                "value": value if isinstance(value, bool) else str(value),
            }, {})

    @staticmethod
    def _paragraph_blocks(page: dict[str, Any], paragraph: int) -> list[dict[str, Any]]:
        return [block for block in page["text_blocks"] if block["paragraph_id"] == paragraph]

    @staticmethod
    def _runs(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Une las líneas de un párrafo en tramos con formato, separadas por espacios.

        `line` y `joined` recuerdan de qué línea sale cada tramo y si su espacio inicial es añadido.
        """
        runs: list[dict[str, Any]] = []
        line = 0
        previous: Optional[dict[str, Any]] = None
        # Las líneas centradas o a la derecha se cortaron a propósito: se conservan sus saltos.
        separator = "\n" if blocks[0].get("alignment") in {"center", "right"} else " "
        for block in blocks:
            # Las letras unidas se separan para poder encontrarlas.
            text = "".join(LIGATURES.get(character, character) for character in block["text"])
            joined = False
            if previous is not None and abs(block["origin"][1] - previous["origin"][1]) > max(block["size"], previous["size"]) * 0.6:
                line += 1
                if not runs[-1]["text"].endswith((" ", "-")) and not text.startswith(" "):
                    text = separator + text
                    joined = True
            runs.append({"text": text, "font": block["font"], "font_xref": block["font_xref"], "size": block["size"], "color": block["color"], "flags": block["flags"], "origin": list(block["origin"]), "line": line, "joined": joined})
            previous = block
        return runs

    def _replace(self, page: dict[str, Any], index: int, edit: dict[str, Any], paragraphs: dict[tuple[int, int], list[dict[str, Any]]]) -> tuple[int, list[str]]:
        """Devuelve cuántas veces se cambió el texto y los motivos por los que otras coincidencias quedaron igual."""
        words = [re.sub(rf"\\?[{_HYPHENS}]", f"[{_HYPHENS}]", re.escape(word)) for word in edit["find"].split()]
        pattern = re.compile(r"\s+".join(words), 0 if edit.get("match_case", True) else re.IGNORECASE)
        count = 0
        locked: list[str] = []
        for paragraph in dict.fromkeys(block["paragraph_id"] for block in page["text_blocks"]):
            key = (index, paragraph)
            blocks = self._paragraph_blocks(page, paragraph)
            runs = paragraphs.get(key) or self._runs(blocks)
            hits = list(pattern.finditer("".join(run["text"] for run in runs)))
            if not hits:
                continue
            reason = next((block["locked_reason"] for block in blocks if block.get("locked_reason")), None)
            if reason:
                locked.extend([reason] * len(hits))
                continue
            count += len(hits)
            for hit in reversed(hits):
                offset, inserted, updated = 0, False, []
                for run in runs:
                    start, end = offset, offset + len(run["text"])
                    offset = end
                    if end <= hit.start() or start >= hit.end():
                        updated.append(run)
                        continue
                    # El reemplazo hereda el formato del primer carácter encontrado.
                    before = run["text"][: max(0, hit.start() - start)]
                    after = run["text"][hit.end() - start:] if hit.end() < end else ""
                    updated.append({**run, "text": before + ("" if inserted else edit["replace"]) + after})
                    inserted = True
                runs = updated
            paragraphs[key] = runs
        return count, locked

    def _add_paragraph(self, page: dict[str, Any], paragraph: int, runs: list[dict[str, Any]], index: int, add: Callable[..., None]) -> None:
        blocks = self._paragraph_blocks(page, paragraph)
        original = self._runs(blocks)
        lines: dict[int, list[int]] = {}
        for position, run in enumerate(original):
            lines.setdefault(run["line"], []).append(position)
        changed = [positions for positions in lines.values() if any(runs[at]["text"] != original[at]["text"] for at in positions)]
        # Si cada línea cambiada sigue cabiendo en su sitio, las demás no se tocan: así no se
        # juntan direcciones, listas ni otras líneas independientes.
        if len(lines) > 1 and all(self._line_fits(page, blocks, runs, original, positions) for positions in changed):
            for positions in changed:
                self._add_text_edit(page, paragraph, [blocks[at] for at in positions], [runs[at] for at in positions], [original[at] for at in positions], index, add)
        else:
            self._add_text_edit(page, paragraph, blocks, runs, original, index, add)

    @staticmethod
    def _line_fits(page: dict[str, Any], blocks: list[dict[str, Any]], runs: list[dict[str, Any]], original: list[dict[str, Any]], positions: list[int]) -> bool:
        if not "".join(runs[at]["text"] for at in positions).strip():
            return False
        line = [blocks[at]["bounds"] for at in positions]
        end = max(bounds["x"] + bounds["width"] for bounds in line)
        growth = sum(
            fitz.get_text_length(runs[at]["text"], fontsize=blocks[at]["size"]) - fitz.get_text_length(original[at]["text"], fontsize=blocks[at]["size"])
            for at in positions
        )
        alignment = blocks[0].get("alignment")
        if alignment in {"center", "right"}:
            # Crece hacia los dos lados, o solo hacia la izquierda.
            start = min(bounds["x"] for bounds in line)
            left = PDFEditScript._left_limit(page, blocks[positions[0]]["paragraph_id"], line)
            right = PDFEditScript._right_limit(page, blocks[positions[0]]["paragraph_id"], line)
            return start - growth >= left if alignment == "right" else start - growth / 2 >= left and end + growth / 2 <= right
        edge = max(block["bounds"]["x"] + block["bounds"]["width"] for block in blocks)
        slack = 2 * max(blocks[at]["size"] for at in positions)
        return end + growth <= min(edge + slack, PDFEditScript._right_limit(page, blocks[positions[0]]["paragraph_id"], line))

    @staticmethod
    def _right_limit(page: dict[str, Any], paragraph: int, area: list[dict[str, float]]) -> float:
        """Hasta dónde puede crecer un texto sin tocar otro ni el margen."""
        x0, x1 = min(b["x"] for b in area), max(b["x"] + b["width"] for b in area)
        y0, y1 = min(b["y"] for b in area), max(b["y"] + b["height"] for b in area)
        others = [block["bounds"] for block in page["text_blocks"] if block["paragraph_id"] != paragraph]
        return min([page["width"] - min(24.0, x0), *(b["x"] - 4 for b in others if b["x"] >= x1 and b["y"] < y1 and b["y"] + b["height"] > y0)])

    @staticmethod
    def _left_limit(page: dict[str, Any], paragraph: int, area: list[dict[str, float]]) -> float:
        x0 = min(b["x"] for b in area)
        y0, y1 = min(b["y"] for b in area), max(b["y"] + b["height"] for b in area)
        others = [block["bounds"] for block in page["text_blocks"] if block["paragraph_id"] != paragraph]
        return max([min(24.0, x0), *(b["x"] + b["width"] + 4 for b in others if b["x"] + b["width"] <= x0 and b["y"] < y1 and b["y"] + b["height"] > y0)])

    def _add_text_edit(self, page: dict[str, Any], paragraph: int, blocks: list[dict[str, Any]], runs: list[dict[str, Any]], original: list[dict[str, Any]], index: int, add: Callable[..., None]) -> None:
        def clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            result = [{key: value for key, value in run.items() if key not in {"line", "joined"}} for run in items]
            if items[0]["joined"] and result[0]["text"].startswith((" ", "\n")):
                result[0]["text"] = result[0]["text"][1:]
            return result

        runs, original = clean(runs), clean(original)
        area = [block["bounds"] for block in blocks]
        x0, y0 = min(b["x"] for b in area), min(b["y"] for b in area)
        x1, y1 = max(b["x"] + b["width"] for b in area), max(b["y"] + b["height"] for b in area)
        others = [block["bounds"] for block in page["text_blocks"] if block["paragraph_id"] != paragraph]
        # El texto nuevo puede ser más largo: se aprovecha el espacio libre hasta el siguiente texto o margen.
        if max(block["origin"][1] for block in blocks) - min(block["origin"][1] for block in blocks) < max(block["size"] for block in blocks) * 0.6:
            x1 = max(x1 + 1, self._right_limit(page, paragraph, area))
        bottom = min([page["height"] - 12, *(b["y"] - 1 for b in others if b["y"] >= y1 - 2 and b["x"] < x1 and b["x"] + b["width"] > x0)])
        add(index, "edit_text", {"x": x0, "y": y0, "width": x1 - x0, "height": max(y1 - y0 + 2, bottom - y0)}, {
            "text": "".join(run["text"] for run in runs),
            "original_text": "".join(run["text"] for run in original),
            "runs": runs,
            "original_runs": original,
            "original_bounds": area,
            "original_align": blocks[0]["alignment"],
        }, {"align": blocks[0]["alignment"]})


def review_for_agent(path: Path) -> dict[str, Any]:
    """Quién firmó, cuándo y si el documento cambió después. No comprueba la identidad ni la validez legal."""
    with PDFProcessor._open(path) as document:
        empty = [{"name": field["field_name"], "page": field["page_index"] + 1 if field["page_index"] is not None else None} for field in empty_signature_fields(document)]
    signatures = [
        {**{key: value for key, value in item.items() if key not in {"page_index", "signed"}}, "page": item["page_index"] + 1 if item["page_index"] is not None else None}
        for item in inspect_signatures(path)
    ]
    return {"signatures": signatures, "empty_signature_fields": empty}


def inspect_for_agent(path: Path, pages: str = "", include_text: bool = True, max_chars: int = 20000) -> dict[str, Any]:
    """Resumen compacto del PDF para decidir qué hacer sin abrir la interfaz."""
    PDFProcessor._open(path).close()
    details = PDFEditorProcessor().inspect(path)
    selected = PDFEditScript._pages({"pages": pages}, details["page_count"])
    remaining = max_chars
    result: list[dict[str, Any]] = []
    next_page: Optional[int] = None
    with fitz.open(str(path)) as document:
        for index in selected:
            page = details["pages"][index]
            entry: dict[str, Any] = {"page": index + 1, "width": round(page["width"], 1), "height": round(page["height"], 1), "rotation": page["rotation"], "images": len(document[index].get_images())}
            if page["image_blocks"]:
                entry["image_list"] = [
                    {"id": image["id"], **{key: round(value, 1) for key, value in image["bounds"].items()}, "occurrences": image["occurrences"],
                     **({"blocked": sorted(image["blocked_actions"])} if image["blocked_actions"] else {})}
                    for image in page["image_blocks"][:_LISTED_IMAGES]
                ]
            if include_text:
                text = document[index].get_text().strip()
                if len(text) > remaining and result:
                    next_page = index + 1
                    break
                entry["text"] = text[:remaining]
                if len(text) > remaining:
                    entry["text_truncated"] = True
                remaining -= len(entry["text"])
            result.append(entry)
        scanned = [index + 1 for index in selected if not details["pages"][index]["text_blocks"] and document[index].get_images()]
    return {
        "path": str(path),
        "page_count": details["page_count"],
        "size_bytes": details["size"],
        "metadata": {key: value for key, value in details["metadata"].items() if value},
        "pages": result,
        "next_page": next_page,
        "scanned_pages": scanned,
        **({"next_step": "Usa run_ocr_pdf para poder leer y buscar el texto de scanned_pages."} if scanned else {}),
        "bookmarks": [{"title": title, "page": page, "level": level} for level, title, page in details["table_of_contents"]],
        "form_fields": [{"name": field["name"], "page": field["page_index"] + 1, "type": field["field_type"], "value": field["value"], "options": field["options"]} for field in details["forms"]],
        "signed": any(signature["signed"] for signature in details["signatures"]),
        **review_for_agent(path),
    }
