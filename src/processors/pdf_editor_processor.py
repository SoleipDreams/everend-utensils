"""Non-destructive PDF editor inspection and export pipeline."""

from __future__ import annotations

import base64
import bisect
import hashlib
import html
import io
import math
import os
import re
import secrets
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from . import pdf_signature
from .pdf_text_edit import ANNOTATION_REASON, DIRECTION_REASON, PageTextEditor, content_origins, is_upright, links_kept, make_warning, needs_shaping
from .pdf_text_fonts import standard_font as _standard_font

if TYPE_CHECKING:
    from ..core.models import CancellationToken


ProgressCallback = Callable[[int], None]

# Annotations whose colour can be rewritten without losing their appearance.
COLORABLE_ANNOTATIONS = {"Highlight", "Underline", "StrikeOut", "Squiggly", "Text", "FreeText", "Square", "Circle", "Line", "Polygon", "PolyLine", "Ink"}
LISTED_ANNOTATIONS = COLORABLE_ANNOTATIONS | {"Stamp", "Caret", "FileAttachment"}


def _hex_color(value: Any, fallback: tuple[float, float, float] = (0, 0, 0)) -> tuple[float, float, float]:
    if isinstance(value, str) and value.startswith("#") and len(value) == 7:
        try:
            return tuple(int(value[index : index + 2], 16) / 255 for index in (1, 3, 5))  # type: ignore[return-value]
        except ValueError:
            return fallback
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        numbers = [float(item) for item in value[:3]]
        return tuple(item / 255 if item > 1 else item for item in numbers)  # type: ignore[return-value]
    return fallback


def _rect(payload: dict[str, Any]) -> fitz.Rect:
    bounds = payload.get("bounds", payload)
    x = float(bounds.get("x", 0))
    y = float(bounds.get("y", 0))
    width = max(1.0, float(bounds.get("width", 1)))
    height = max(1.0, float(bounds.get("height", 1)))
    return fitz.Rect(x, y, x + width, y + height)


def _page_rect(page: fitz.Page, payload: dict[str, Any]) -> fitz.Rect:
    """Convert top-left display coordinates to the unrotated page space used by PyMuPDF."""
    return _rect(payload)


def _union(bounds: list[dict[str, Any]]) -> fitz.Rect:
    rects = [_rect({"bounds": item}) for item in bounds]
    result = fitz.Rect(rects[0])
    for rect in rects[1:]:
        result |= rect
    return result


def _same_rect(left: fitz.Rect, right: fitz.Rect, tolerance: float = 0.75) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(left, right))


def _run_styles(runs: Any) -> list[tuple[Any, ...]]:
    """Flatten runs to one style per character so different splits compare equal."""
    if not isinstance(runs, list):
        return []
    return [
        (character, run.get("font_xref"), run.get("size"), run.get("color"), run.get("flags"))
        for run in runs if isinstance(run, dict)
        for character in str(run.get("text", ""))
    ]


def _run_baselines(runs: Any) -> list[float]:
    """Baseline of every line, top to bottom. Superscripts belong to the line of the larger text."""
    spans = sorted(
        (float(run["origin"][1]), float(run.get("size") or 11))
        for run in runs or [] if isinstance(run, dict) and run.get("origin") and str(run.get("text", "")).strip()
    )
    lines: list[tuple[float, float]] = []
    for baseline, size in spans:
        if lines and baseline - lines[-1][0] < 0.5 * max(size, lines[-1][1]):
            if size > lines[-1][1]:
                lines[-1] = (baseline, size)
        else:
            lines.append((baseline, size))
    return [baseline for baseline, _ in lines]


def _is_unchanged_edit(item: dict[str, Any]) -> bool:
    """A selected paragraph or image that was never modified must keep its original rendering."""
    payload = item.get("payload") or {}
    item_type = item.get("type")
    if item_type == "edit_image":
        return payload.get("action", "move") == "move" and _same_rect(_rect(item), _rect({"bounds": payload["original_bounds"]}))
    if item_type == "edit_annotation":
        return payload.get("action", "update") == "update" and "text" not in payload and "color" not in payload
    if item_type not in {"edit_text", "replace_text"} or "original_text" not in payload:
        return False
    if payload.get("text") != payload.get("original_text"):
        return False
    if "original_runs" not in payload:
        return True
    original_bounds = payload.get("original_bounds")
    # A wider or taller box alone does not justify writing the text again.
    moved = bool(original_bounds) and abs(_rect(item).tl - _union(original_bounds).tl) > 0.75
    return not moved and _run_styles(payload.get("runs")) == _run_styles(payload.get("original_runs"))


def _fallback_font_path(bold: bool = False, italic: bool = False) -> Path | None:
    windows_font = "arialbi.ttf" if bold and italic else "arialbd.ttf" if bold else "ariali.ttf" if italic else "arial.ttf"
    linux_font = "DejaVuSans-BoldOblique.ttf" if bold and italic else "DejaVuSans-Bold.ttf" if bold else "DejaVuSans-Oblique.ttf" if italic else "DejaVuSans.ttf"
    candidates = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / windows_font, Path("/usr/share/fonts/truetype/dejavu") / linux_font]
    return next((path for path in candidates if path.is_file()), None)


def _lacks_glyphs(font: fitz.Font, text: str) -> bool:
    return any(not character.isspace() and not font.has_glyph(ord(character)) for character in text)


def _open_pdf(path: Path, password: str = "") -> fitz.Document:
    if not path.exists():
        raise FileNotFoundError(f"No se encontro el archivo: {path}")
    document = fitz.open(str(path))
    if document.needs_pass and not document.authenticate(password):
        document.close()
        raise PermissionError("El PDF esta protegido. Introduce una contrasena valida.")
    if not document.is_pdf:
        document.close()
        raise ValueError("El archivo seleccionado no es un PDF valido.")
    return document


def _encryption_options(export_options: dict[str, Any]) -> dict[str, Any] | None:
    """Translate the manifest's protection settings into PyMuPDF save options. Messages never include a password."""
    settings = export_options.get("encryption")
    if not settings:
        return None
    user_password = str(settings.get("user_password") or "")
    if not user_password:
        raise ValueError("Escribe la contraseña para abrir el PDF protegido.")
    owner_password = str(settings.get("owner_password") or "") or secrets.token_urlsafe(24)
    if owner_password == user_password:
        raise ValueError("La contraseña de propietario debe ser distinta de la contraseña para abrir.")
    if any(len(value.encode("utf-8")) > 127 for value in (user_password, owner_password)):
        raise ValueError("La contraseña es demasiado larga. El máximo es de 127 bytes.")
    if export_options.get("post_actions"):
        raise ValueError("Los archivos adicionales no se pueden generar a partir de un PDF con contraseña. Desactívalos o quita la contraseña.")
    permissions = fitz.PDF_PERM_ACCESSIBILITY
    if settings.get("allow_print", True):
        permissions |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
    if settings.get("allow_copy", True):
        permissions |= fitz.PDF_PERM_COPY
    if settings.get("allow_modify", True):
        permissions |= fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ASSEMBLE
    return {"encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": user_password, "owner_pw": owner_password, "permissions": permissions}


def _bounds(rect: fitz.Rect) -> dict[str, float]:
    return {"x": rect.x0, "y": rect.y0, "width": rect.width, "height": rect.height}


def _to_hex(color: Any) -> str | None:
    values = [float(value) for value in color or []]
    if len(values) == 1:
        values *= 3
    elif len(values) == 4:
        values = [(1 - value) * (1 - values[3]) for value in values[:3]]
    return "#" + "".join(f"{round(min(1.0, max(0.0, value)) * 255):02x}" for value in values) if len(values) == 3 else None


def _describe_annotation(document: fitz.Document, annot: fitz.Annot) -> dict[str, Any]:
    kind = annot.type[1]
    colors = annot.colors or {}
    info = annot.info
    entry: dict[str, Any] = {
        "xref": annot.xref,
        "type": kind,
        "bounds": _bounds(annot.rect),
        "text": str(info.get("content") or "").replace("\r\n", "\n").replace("\r", "\n"),
        "author": info.get("title") or "",
        "color": _to_hex(colors.get("stroke")),
        "fill": _to_hex(colors.get("fill")),
        "opacity": annot.opacity if 0 <= annot.opacity <= 1 else 1,
        "stroke_width": (annot.border or {}).get("width") or 1,
        "can_edit_color": kind in COLORABLE_ANNOTATIONS,
    }
    if entry["stroke_width"] < 0:
        entry["stroke_width"] = 1
    vertices = annot.vertices or []
    if kind in {"Highlight", "Underline", "StrikeOut", "Squiggly"}:
        entry["rects"] = [_bounds(fitz.Quad(vertices[index:index + 4]).rect) for index in range(0, len(vertices) - 3, 4)]
    elif kind == "Ink":
        entry["strokes"] = [[[float(x), float(y)] for x, y in stroke] for stroke in vertices]
    elif kind in {"Line", "PolyLine", "Polygon"}:
        entry["strokes"] = [[[float(x), float(y)] for x, y in vertices]]
    elif kind == "FreeText":
        # The stroke entry of a text box is its background; the text colour lives in the default appearance.
        appearance = document.xref_get_key(annot.xref, "DA")[1]
        numbers = r"((?:[\d.]+\s+){%s})%s\b"
        color = next((found for count, name in ((3, "rg"), (1, "g"), (4, "k")) if (found := re.search(numbers % (count, name), appearance))), None)
        size = re.search(r"([\d.]+)\s+Tf\b", appearance)
        entry["fill"] = entry["color"]
        entry["color"] = _to_hex(color[1].split()) if color else "#000000"
        entry["font_size"] = float(size[1]) if size and float(size[1]) else 12
    return entry


def _detach_replies(document: fitz.Document, page_index: int) -> list[tuple[int, int]]:
    """Unlink the replies of a page, which insert_pdf would otherwise drop. Returns (reply, parent) positions."""
    page = document[page_index]
    xrefs = [annot.xref for annot in page.annots() or []]
    replies: list[tuple[int, int]] = []
    for position, xref in enumerate(xrefs):
        kind, value = document.xref_get_key(xref, "IRT")
        if kind == "xref":
            parent = int(value.split()[0])
            if parent in xrefs:
                replies.append((position, xrefs.index(parent)))
                document.xref_set_key(xref, "IRT", "null")
    return replies


def _scanned_text_areas(page: fitz.Page, areas: list[fitz.Rect]) -> list[fitz.Rect]:
    """Areas whose text is only the invisible layer that OCR adds over a scanned image."""
    if not areas or not page.get_images():
        return []
    spans = [(fitz.Rect(span["bbox"]), span["type"] == 3) for span in page.get_texttrace()]
    result = []
    for area in areas:
        inside = [hidden for box, hidden in spans if (box.tl + box.br) / 2 in area]
        if inside and all(inside):
            result.append(area)
    return result


def _is_scanned_edit(item: dict[str, Any], scanned: list[fitz.Rect]) -> bool:
    bounds = (item.get("payload") or {}).get("original_bounds") or [item.get("bounds")]
    return any(_same_rect(_rect({"bounds": entry}), area, 0.01) for entry in bounds for area in scanned)


def _paper_color(page: fitz.Page, area: fitz.Rect) -> tuple[float, float, float]:
    """The most frequent colour around some text, which is that of its background."""
    clip = ((area + (-2, -2, 2, 2)) * page.rotation_matrix) & page.rect
    _, color = page.get_pixmap(clip=clip, dpi=100, alpha=False, colorspace=fitz.csRGB).color_topusage()
    return tuple(value / 255 for value in color[:3])


class PDFEditorProcessor:
    """Inspects PDFs and materializes a versioned edit manifest into a new file."""

    @staticmethod
    def _export_save_options(export_options: dict[str, Any]) -> dict[str, Any]:
        """Translate the manifest's compression choice into PyMuPDF save options."""
        compressed = bool(export_options.get("optimize", True))
        return {
            "garbage": 4 if compressed else 0,
            "deflate": compressed,
            "clean": False,
        }

    @staticmethod
    def fingerprint(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def inspect(self, input_path: Path, password: str = "") -> dict[str, Any]:
        document = _open_pdf(input_path, password)
        try:
            # Rechecking needs_pass after authentication can invalidate the
            # decrypted stream state in recent MuPDF versions.
            encrypted = bool((document.metadata or {}).get("encryption"))
            pages: list[dict[str, Any]] = []
            forms: list[dict[str, Any]] = []
            signatures: list[dict[str, Any]] = []
            font_names: set[str] = set()
            image_count = 0
            text_block_count = 0
            font_cache: dict[int, fitz.Font | None] = {}
            for page_index, page in enumerate(document):
                text_blocks: list[dict[str, Any]] = []
                image_blocks: list[dict[str, Any]] = []
                extracted = page.get_text("dict")
                # Table borders can separate paragraphs even when their line spacing is ordinary.
                horizontal_rules: list[tuple[float, float, float]] = []
                vertical_rules: list[tuple[float, float, float]] = []
                for drawing in page.get_drawings():
                    color = drawing.get("color") or drawing.get("fill")
                    if color and min(color) > 0.92:
                        continue
                    for shape in drawing.get("items", []):
                        if shape[0] == "l":
                            a, b = shape[1], shape[2]
                            if abs(a.y - b.y) <= 1 and abs(a.x - b.x) >= 8:
                                horizontal_rules.append(((a.y + b.y) / 2, min(a.x, b.x), max(a.x, b.x)))
                            elif abs(a.x - b.x) <= 1 and abs(a.y - b.y) >= 8:
                                vertical_rules.append(((a.x + b.x) / 2, min(a.y, b.y), max(a.y, b.y)))
                        elif shape[0] == "re":
                            r = shape[1]
                            if r.width >= 8 and r.height <= 2:
                                horizontal_rules.append(((r.y0 + r.y1) / 2, r.x0, r.x1))
                            elif r.width <= 2 and r.height >= 8:
                                vertical_rules.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
                            elif r.width >= 8 and drawing.get("color") is not None:
                                horizontal_rules.extend(((r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)))
                                if r.height >= 8:
                                    vertical_rules.extend(((r.x0, r.y0, r.y1), (r.x1, r.y0, r.y1)))
                # PDF font resource names may have a six-letter subset prefix.
                font_xrefs: dict[str, list[int]] = {}

                def font_key(name: str) -> str:
                    name = name.split("+", 1)[-1]
                    key = "".join(ch for ch in name.casefold() if ch.isalnum()).replace("regular", "")
                    return key[:-2] if key.endswith("mt") else key

                for resource in page.get_fonts(full=True):
                    name = font_key(str(resource[3]))
                    xref = int(resource[0])
                    if xref not in font_xrefs.setdefault(name, []):
                        font_xrefs[name].append(xref)

                def matching_font_xref(name: str, text: str) -> int | None:
                    type3 = re.fullmatch(r"Type3 \((\d+) 0 R\)", name)
                    if type3 and any(int(type3[1]) in xrefs for xrefs in font_xrefs.values()):
                        return int(type3[1])
                    candidates = font_xrefs.get(font_key(name), [])
                    if len(candidates) < 2:
                        return candidates[0] if candidates else None
                    for xref in candidates:
                        if xref not in font_cache:
                            try:
                                data = document.extract_font(xref)[3]
                                font_cache[xref] = fitz.Font(fontbuffer=data) if data else None
                            except Exception:
                                font_cache[xref] = None
                    return max(candidates, key=lambda xref: sum(bool(font_cache[xref] and font_cache[xref].has_glyph(ord(ch))) for ch in text if not ch.isspace()))
                raw_spans: dict[tuple[Any, ...], dict[str, Any]] | None = None

                def span_key(span: dict[str, Any]) -> tuple[Any, ...]:
                    return (str(span.get("font", "")), *(round(float(v), 2) for v in span["bbox"]))

                def split_table_line(line: dict[str, Any]) -> list[dict[str, Any]]:
                    nonlocal raw_spans
                    x0, y0, x1, y1 = line["bbox"]
                    mid_y = (y0 + y1) / 2
                    boundaries = sorted({x for x, top, bottom in vertical_rules if x0 < x < x1 and top <= mid_y <= bottom})
                    if not boundaries:
                        return [line]
                    groups: dict[int, list[dict[str, Any]]] = {}
                    for span in line.get("spans", []):
                        if not str(span.get("text", "")).strip():
                            continue
                        sx0, _, sx1, _ = span["bbox"]
                        crossings = [x for x in boundaries if sx0 < x < sx1]
                        if not crossings:
                            groups.setdefault(bisect.bisect_right(boundaries, (sx0 + sx1) / 2), []).append(span)
                            continue
                        if raw_spans is None:
                            raw = page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
                            raw_spans = {span_key(raw_span): raw_span for raw_block in raw.get("blocks", []) if raw_block.get("type") == 0 for raw_line in raw_block.get("lines", []) for raw_span in raw_line.get("spans", [])}
                        raw_span = raw_spans.get(span_key(span))
                        if not raw_span:
                            groups.setdefault(bisect.bisect_right(boundaries, (sx0 + sx1) / 2), []).append(span)
                            continue
                        char_groups: dict[int, list[dict[str, Any]]] = {}
                        for char in raw_span.get("chars", []):
                            cx0, _, cx1, _ = char["bbox"]
                            if char.get("synthetic") and str(char.get("c", "")).isspace() and any(cx0 <= x <= cx1 for x in boundaries):
                                continue
                            char_groups.setdefault(bisect.bisect_right(boundaries, (cx0 + cx1) / 2), []).append(char)
                        for key, chars in char_groups.items():
                            text = "".join(str(char.get("c", "")) for char in chars)
                            if not text.strip():
                                continue
                            bbox = (min(char["bbox"][0] for char in chars), min(char["bbox"][1] for char in chars), max(char["bbox"][2] for char in chars), max(char["bbox"][3] for char in chars))
                            groups.setdefault(key, []).append({**span, "text": text, "bbox": bbox, "origin": chars[0].get("origin", span.get("origin"))})
                    segments = []
                    for key in sorted(groups):
                        spans = groups[key]
                        bbox = (min(span["bbox"][0] for span in spans), min(span["bbox"][1] for span in spans), max(span["bbox"][2] for span in spans), max(span["bbox"][3] for span in spans))
                        segments.append({**line, "bbox": bbox, "spans": spans})
                    return segments or [line]

                own_letters = content_origins(page)
                paragraph_counter = 0
                current_paragraph_id: int | None = None
                previous_line_bbox: tuple[float, float, float, float] | None = None
                previous_font_size = 11.0
                for block_index, block in enumerate(extracted.get("blocks", [])):
                    if block.get("type") == 1:
                        image_count += 1
                        x0, y0, x1, y1 = block.get("bbox", (0, 0, 0, 0))
                        if x1 > x0 and y1 > y0:
                            image_blocks.append({"id": f"image-{block_index}", "bounds": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}})
                        current_paragraph_id = None
                        previous_line_bbox = None
                        continue
                    if block.get("type") != 0:
                        continue
                    for line in (segment for original_line in block.get("lines", []) for segment in split_table_line(original_line)):
                        spans = [span for span in line.get("spans", []) if str(span.get("text", "")).strip()]
                        if not spans:
                            continue
                        line_bbox = tuple(float(value) for value in line.get("bbox", spans[0]["bbox"]))
                        line_text = "".join(str(span.get("text", "")) for span in spans).lstrip()
                        line_font_size = max(float(span.get("size", 11)) for span in spans)
                        starts_list_item = line_text.startswith(("•", "·", "▪", "●", "○"))
                        starts_new_paragraph = current_paragraph_id is None or starts_list_item
                        if previous_line_bbox is not None:
                            vertical_step = line_bbox[1] - previous_line_bbox[1]
                            size_reference = max(previous_font_size, line_font_size, 1.0)
                            indent_change = abs(line_bbox[0] - previous_line_bbox[0]) > size_reference * 2.5
                            same_line_or_out_of_order = vertical_step <= size_reference * 0.45
                            previous_mid = (previous_line_bbox[1] + previous_line_bbox[3]) / 2
                            current_mid = (line_bbox[1] + line_bbox[3]) / 2
                            overlap_left = max(previous_line_bbox[0], line_bbox[0])
                            overlap_right = min(previous_line_bbox[2], line_bbox[2])
                            divider = any(previous_mid + size_reference * 0.35 < rule_y < current_mid - size_reference * 0.35
                                          and min(overlap_right, rule_right) - max(overlap_left, rule_left) > 4
                                          for rule_y, rule_left, rule_right in horizontal_rules)
                            starts_new_paragraph = starts_new_paragraph or same_line_or_out_of_order or vertical_step > size_reference * 1.45 or indent_change or divider
                        if starts_new_paragraph:
                            current_paragraph_id = paragraph_counter
                            paragraph_counter += 1
                        for span in spans:
                            text = str(span.get("text", ""))
                            font_names.add(str(span.get("font") or "Helvetica"))
                            text_block_count += 1
                            x0, y0, x1, y1 = span["bbox"]
                            text_blocks.append(
                                {
                                    # Some fonts map the space glyph to a no-break space, which neither wraps nor matches a search.
                                    "text": text.replace("\u00a0", " "),
                                    "bounds": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
                                    "font": span.get("font", "Helvetica"),
                                    "font_xref": matching_font_xref(str(span.get("font", "")), text),
                                    "ascender": span.get("ascender"),
                                    "descender": span.get("descender"),
                                    "size": span.get("size", 11),
                                    "color": span.get("color", 0),
                                    "paragraph_id": current_paragraph_id,
                                    "origin": list(span.get("origin", (x0, y1))),
                                    "flags": span.get("flags", 0),
                                    # Text that the engine cannot rewrite yet, with the reason to show.
                                    **({"locked_reason": DIRECTION_REASON} if not is_upright(line.get("dir", (1, 0)), line.get("wmode", 0))
                                       else {"locked_reason": ANNOTATION_REASON} if own_letters is not None and tuple(round(value) for value in span["origin"]) not in own_letters else {}),
                                }
                            )
                        previous_line_bbox = line_bbox
                        previous_font_size = line_font_size

                # Annotations are few in most documents, so they travel with their page.
                annotations = [_describe_annotation(document, annot) for annot in page.annots() or [] if annot.type[1] in LISTED_ANNOTATIONS]

                page_forms = list(page.widgets() or [])
                for widget in page_forms:
                    item = {
                        "page_index": page_index,
                        "name": widget.field_name or f"field-{page_index}-{widget.xref}",
                        "field_type": widget.field_type_string or "unknown",
                        "value": widget.field_value,
                        "flags": widget.field_flags,
                        "help": widget.field_label or "",
                        "required": bool(widget.field_flags & fitz.PDF_FIELD_IS_REQUIRED),
                        "read_only": bool(widget.field_flags & fitz.PDF_FIELD_IS_READ_ONLY),
                        "options": list(widget.choice_values or []),
                        "xref": widget.xref,
                        "bounds": {
                            "x": widget.rect.x0,
                            "y": widget.rect.y0,
                            "width": widget.rect.width,
                            "height": widget.rect.height,
                        },
                    }
                    forms.append(item)
                    if widget.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                        value_kind, _ = document.xref_get_key(widget.xref, "V")
                        signatures.append(
                            {
                                "field_name": item["name"],
                                "page_index": page_index,
                                "signed": value_kind != "null",
                            }
                        )

                pages.append(
                    {
                        "id": f"source-{page_index}",
                        "source_index": page_index,
                        "width": page.cropbox.width,
                        "height": page.cropbox.height,
                        "rotation": page.rotation,
                        "text_blocks": text_blocks,
                        "image_blocks": image_blocks,
                        "annotations": annotations,
                    }
                )

            # Signatures without a stamp, or whose field is not on any page, count as well.
            reviewed = {item["field_name"]: item for item in pdf_signature.inspect_signatures(input_path, password)}
            signatures = [{**item, **reviewed.pop(item["field_name"], {}), "page_index": item["page_index"]} for item in signatures]
            signatures.extend(reviewed.values())

            catalog = document.pdf_catalog()
            acroform_kind, acroform_value = document.xref_get_key(catalog, "AcroForm")
            has_xfa = False
            if acroform_kind == "xref":
                acroform_xref = int(acroform_value.split()[0])
                has_xfa = document.xref_get_key(acroform_xref, "XFA")[0] != "null"

            return {
                "path": str(input_path.resolve()),
                "name": input_path.name,
                "size": input_path.stat().st_size,
                "fingerprint": self.fingerprint(input_path),
                "page_count": document.page_count,
                "fonts": sorted(font_names, key=str.casefold),
                "image_count": image_count,
                "text_block_count": text_block_count,
                "pages": pages,
                "forms": forms,
                "signatures": signatures,
                "has_xfa": has_xfa,
                "encrypted": encrypted,
                "metadata": document.metadata or {},
                "table_of_contents": document.get_toc(simple=True),
            }
        finally:
            document.close()

    def extract_fonts(self, input_path: Path, page_index: int, xrefs: list[int], password: str = "") -> list[dict[str, Any]]:
        """Return embedded fonts referenced by a page for local editor rendering."""
        document = _open_pdf(input_path, password)
        try:
            if page_index < 0 or page_index >= document.page_count:
                raise ValueError("La página indicada no existe.")
            if len(xrefs) > 128:
                raise ValueError("Se solicitaron demasiadas fuentes.")
            allowed = {int(entry[0]) for entry in document[page_index].get_fonts(full=True)}
            fonts: list[dict[str, Any]] = []
            for xref in dict.fromkeys(int(value) for value in xrefs):
                if xref not in allowed:
                    raise ValueError("La fuente solicitada no pertenece a la página.")
                try:
                    name, extension, _, data = document.extract_font(xref)
                except Exception:
                    continue
                if data and extension in {"ttf", "otf"} and len(data) <= 20 * 1024 * 1024:
                    fonts.append({"xref": xref, "name": name, "extension": extension, "data": base64.b64encode(data).decode("ascii")})
            return fonts
        finally:
            document.close()

    def export(
        self,
        input_path: Path,
        output_path: Path,
        manifest: dict[str, Any],
        *,
        password: str = "",
        signature: dict[str, Any] | None = None,
        progress_callback: ProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> dict[str, Any]:
        # Imported here because src.core loads this module through its operation service.
        from ..core.models import CancellationToken

        token = cancellation_token or CancellationToken()
        if int(manifest.get("schema_version", 0)) != 1:
            raise ValueError("Version de manifiesto del editor no compatible.")
        expected_fingerprint = str(manifest.get("source", {}).get("fingerprint", ""))
        if expected_fingerprint and expected_fingerprint != self.fingerprint(input_path):
            raise ValueError("El PDF original cambio desde que se abrio el editor.")

        output_path = output_path.resolve()
        if output_path == input_path.resolve():
            raise ValueError("El editor no sobrescribe el PDF original. Usa Guardar como.")
        encryption = _encryption_options(manifest.get("export_options") or {})
        output_path.parent.mkdir(parents=True, exist_ok=True)
        token.raise_if_cancelled()
        self._report(progress_callback, 5)

        temporary = tempfile.NamedTemporaryFile(
            prefix=f".{output_path.stem}-",
            suffix=".pdf",
            dir=output_path.parent,
            delete=False,
        )
        temporary.close()
        temporary_path = Path(temporary.name)
        signed_path = temporary_path.with_name(f"{temporary_path.stem}-signed.pdf")

        sources: dict[Path, fitz.Document] = {}
        result_document: fitz.Document | None = None
        warnings: list[dict[str, Any]] = []
        measured_fonts: dict[Any, Any] = {}
        try:
            main_document = _open_pdf(input_path, password)
            sources[input_path.resolve()] = main_document
            signing = bool(signature and signature.get("enabled"))
            stamp: fitz.Document | None = None
            if signature and signing:
                manifest, signature, stamp = self._take_stamp(manifest, signature)
            present = pdf_signature.inspect_signatures(input_path, password)
            # Nothing but the signature, or a filled field that the signatures allow: the file only grows.
            untouched = self._keep_signatures(main_document, input_path, manifest, password, present, temporary_path, signing)
            if untouched is not None:
                token.raise_if_cancelled()
                signature_result = None
                if signature and signing:
                    signature_result = {**pdf_signature.sign(untouched, signed_path, signature, password, stamp), "incremental": True}
                elif untouched != temporary_path:
                    shutil.copyfile(untouched, temporary_path)
                final_candidate = signed_path if signing else temporary_path
                with fitz.open(str(final_candidate)) as check:
                    still_encrypted = bool(check.needs_pass)
                    if still_encrypted and not check.authenticate(password):
                        raise RuntimeError("La validación final no pudo comprobar la contraseña del PDF.")
                    page_count = check.page_count
                os.replace(final_candidate, output_path)
                self._report(progress_callback, 100)
                return {
                    "output_files": [str(output_path)],
                    "page_count": page_count,
                    "signed": bool(signature_result),
                    "signature": signature_result,
                    "encrypted": still_encrypted,
                    "kept_signatures": len(present),
                    "removed_signatures": [],
                    "warnings": [],
                    "warning_details": [],
                }
            affected = present + self._imported_signatures(input_path, manifest)
            if affected and (manifest.get("export_options") or {}).get("signatures") != "remove":
                raise pdf_signature.SignaturesAffectedError(
                    "Los cambios invalidan las firmas de este documento: " + "; ".join(map(pdf_signature.describe, affected))
                    + ". Elige si quieres quitarlas de la copia, o quitarlas y volver a firmar con tu certificado."
                )
            removal = pdf_signature.removal_details(affected)
            warnings.extend(make_warning(None, None, "signatures_removed", message) for message in removal.get("warnings", []))
            result_document = fitz.open()
            page_specs = list(manifest.get("pages") or [])
            if not page_specs:
                page_specs = [
                    {"id": f"source-{index}", "kind": "source", "source_index": index}
                    for index in range(main_document.page_count)
                ]

            source_to_result: dict[int, int] = {}
            replies: dict[tuple[Path, int], list[tuple[int, int]]] = {}
            for target_index, page_spec in enumerate(page_specs):
                token.raise_if_cancelled()
                kind = str(page_spec.get("kind", "source"))
                if kind == "blank":
                    result_document.new_page(
                        width=float(page_spec.get("width", 595)),
                        height=float(page_spec.get("height", 842)),
                    )
                elif kind == "image":
                    width = float(page_spec.get("width", 595))
                    height = float(page_spec.get("height", 842))
                    page = result_document.new_page(width=width, height=height)
                    image_path = self._required_asset(page_spec.get("asset_path"), "imagen de pagina")
                    page.insert_image(page.rect, filename=str(image_path), keep_proportion=True)
                else:
                    source_path = Path(str(page_spec.get("source_path") or input_path)).resolve()
                    source_document = sources.get(source_path)
                    if source_document is None:
                        source_document = _open_pdf(source_path, str(page_spec.get("password", "")))
                        sources[source_path] = source_document
                    source_index = int(page_spec.get("source_index", 0))
                    if source_index < 0 or source_index >= source_document.page_count:
                        raise ValueError(f"La pagina de origen {source_index + 1} no existe.")
                    reply_key = (source_path, source_index)
                    if reply_key not in replies:
                        replies[reply_key] = _detach_replies(source_document, source_index)
                    result_document.insert_pdf(
                        source_document,
                        from_page=source_index,
                        to_page=source_index,
                        links=True,
                        annots=True,
                        widgets=True,
                        join_duplicates=True,
                    )
                    if replies[reply_key]:
                        copied = [annot.xref for annot in result_document[target_index].annots() or []]
                        for reply, parent in replies[reply_key]:
                            result_document.xref_set_key(copied[reply], "IRT", f"{copied[parent]} 0 R")
                    if source_path == input_path.resolve() and source_index not in source_to_result:
                        source_to_result[source_index] = target_index

                page = result_document[target_index]
                if "rotation" in page_spec:
                    page.set_rotation(int(page_spec["rotation"]) % 360)
                self._report(progress_callback, 5 + int(20 * (target_index + 1) / max(1, len(page_specs))))

            # Before anything is drawn or flattened, so that no stamp is left as if it still meant something.
            removed_fields = set(pdf_signature.remove_signatures(result_document)) if affected else set()

            bookmarks = (manifest.get("document_operations") or {}).get("bookmarks")
            if bookmarks is None:
                self._restore_table_of_contents(main_document, result_document, source_to_result)
            else:
                self._write_bookmarks(result_document, bookmarks, [str(spec.get("id")) for spec in page_specs])
            objects = sorted(manifest.get("objects") or [], key=lambda item: int(item.get("z_index", 0)))
            page_index_by_id = {str(spec.get("id")): index for index, spec in enumerate(page_specs)}
            objects_by_page: dict[int, list[dict[str, Any]]] = {}
            for item in objects:
                page_index = page_index_by_id.get(str(item.get("page_id")))
                if page_index is None:
                    continue
                if item.get("type") == "form_field" and (item.get("payload") or {}).get("existing") and item["payload"].get("name") in removed_fields:
                    continue
                objects_by_page.setdefault(page_index, []).append(item)

            for page_index, page_objects in objects_by_page.items():
                token.raise_if_cancelled()
                page = result_document[page_index]
                changed = [item for item in page_objects if not _is_unchanged_edit(item)]
                source_path = Path(str(page_specs[page_index].get("source_path") or input_path)).resolve()
                annotation_edits = [item for item in changed if item.get("type") == "edit_annotation"]
                if annotation_edits:
                    # Before anything else is added, so that positions match those of the source page.
                    self._edit_annotations(page, annotation_edits, sources.get(source_path), int(page_specs[page_index].get("source_index", 0)))
                    changed = [item for item in changed if item.get("type") != "edit_annotation"]
                # Letters that a font lacks are replaced and reported, unless the manifest forbids it.
                allow_fallback = (manifest.get("export_options") or {}).get("allow_font_fallback") is not False

                text_edits = [item for item in changed if item.get("type") in {"edit_text", "replace_text"}]
                text_editor = PageTextEditor(page, sources.get(source_path), int(page_specs[page_index].get("source_index", 0)), allow_fallback, warnings, measured_fonts) if text_edits else None

                # Images first: locating them relies on the page's original content stream.
                moved_images = self._remove_edited_images(page, [item for item in changed if item.get("type") == "edit_image"])
                edited_areas = [_page_rect(page, {"bounds": bounds}) for item in text_edits for bounds in (item.get("payload") or {}).get("original_bounds") or [item.get("bounds")]]
                scanned_areas = _scanned_text_areas(page, edited_areas)
                scanned_items = {id(item) for item in text_edits if scanned_areas and _is_scanned_edit(item, scanned_areas)}
                papers = [_paper_color(page, rect) for rect in scanned_areas]
                if text_editor is not None:
                    text_editor.remove([item for item in text_edits if id(item) not in scanned_items])
                    text_editor.remove([item for item in text_edits if id(item) in scanned_items], hidden=True)
                if scanned_areas:
                    # What is read there belongs to the scan, so its pixels have to go as well.
                    # Accents may rise above the recognized box, hence the margin.
                    for rect, paper in zip(scanned_areas, papers):
                        margin = min(rect.width, rect.height)
                        page.add_redact_annot(rect + (-margin * 0.05, -margin * 0.12, margin * 0.05, margin * 0.05), fill=paper, cross_out=False)
                    with links_kept(page):
                        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=fitz.PDF_REDACT_LINE_ART_NONE, text=fitz.PDF_REDACT_TEXT_NONE)

                # Edited originals are written back before any redaction runs. Otherwise a redaction
                # drawn over an edited paragraph would leave the rewritten text readable below it.
                pending_edits = sum(item.get("type") in {"edit_text", "replace_text", "edit_image"} for item in changed)
                redactions: list[dict[str, Any]] = []
                for item in changed:
                    item_type = str(item.get("type", ""))
                    if item_type == "redaction":
                        redactions.append(item)
                        continue
                    if redactions and not pending_edits:
                        self._apply_true_redactions(page, redactions)
                        redactions = []
                    if item_type == "edit_image":
                        self._insert_edited_image(page, item, moved_images.get(id(item)))
                    else:
                        # The font of a scan cannot be recovered, so its text always uses a similar one.
                        self._apply_object(page, item, sources.get(source_path), allow_fallback or id(item) in scanned_items, text_editor, id(item) in scanned_items)
                    pending_edits -= item_type in {"edit_text", "replace_text", "edit_image"}
                if redactions:
                    self._apply_true_redactions(page, redactions)
                if text_editor is not None:
                    text_editor.close()
                self._report(progress_callback, 25 + int(45 * (page_index + 1) / max(1, result_document.page_count)))

            # Object coordinates refer to the uncropped page, so the crop goes after them and
            # before headers and footers, which belong to the visible area.
            for page_index, page_spec in enumerate(page_specs):
                crop = page_spec.get("crop")
                if isinstance(crop, dict):
                    page = result_document[page_index]
                    visible = page.cropbox
                    requested = (_rect(crop) + (visible.x0, visible.y0, visible.x0, visible.y0)) & visible
                    if requested.is_empty:
                        raise ValueError(f"El recorte de la página {page_index + 1} queda fuera de la página.")
                    page.set_cropbox(requested)

            self._apply_document_operations(result_document, manifest.get("document_operations") or {})
            export_options = manifest.get("export_options") or {}
            if export_options.get("flatten_annotations") or export_options.get("flatten_forms"):
                result_document.bake(
                    annots=bool(export_options.get("flatten_annotations")),
                    widgets=bool(export_options.get("flatten_forms")),
                )
            token.raise_if_cancelled()
            save_options = self._export_save_options(export_options)
            if any(item.get("type") in {"redaction", "edit_image", "edit_text", "replace_text"} for item in objects):
                # Removed text and images survive as orphan objects unless they are collected.
                save_options["garbage"] = 4
            if affected:
                save_options["garbage"] = max(1, save_options["garbage"])
            # Signing needs a file encrypted by pyHanko, so until then the copy stays in memory.
            unprotected = io.BytesIO() if encryption and signing else None
            result_document.save(
                unprotected or str(temporary_path),
                # PyMuPDF's content-stream cleaner can discard the visual
                # appearance of content inserted after a redaction. Garbage
                # collection and deflate are applied only when compression is
                # selected in the export dialog.
                **save_options,
                **(encryption if encryption and not signing else {}),
            )
            result_document.close()
            result_document = None
            self._report(progress_callback, 80)

            if unprotected is not None and encryption:
                pdf_signature.encrypt_for_signing(unprotected, temporary_path, encryption)
            final_candidate = temporary_path
            signature_result = None
            if signature and signing:
                token.raise_if_cancelled()
                signature_result = pdf_signature.sign(temporary_path, signed_path, signature, encryption["owner_pw"] if encryption else "", stamp)
                final_candidate = signed_path
                self._report(progress_callback, 95)

            with fitz.open(str(final_candidate)) as check:
                if encryption and (not check.needs_pass or not check.authenticate(encryption["user_pw"])):
                    raise RuntimeError("La validación final no pudo comprobar la contraseña del PDF.")
                if check.page_count != len(page_specs):
                    raise RuntimeError("La validacion final detecto un numero de paginas inesperado.")
            os.replace(final_candidate, output_path)
            self._report(progress_callback, 100)
            return {
                "output_files": [str(output_path)],
                "page_count": len(page_specs),
                "signed": bool(signature_result),
                "signature": signature_result,
                "encrypted": bool(encryption),
                "kept_signatures": 0,
                "removed_signatures": removal.get("removed_signatures", []),
                "warnings": [entry["message"] for entry in warnings],
                "warning_details": warnings,
            }
        finally:
            if result_document is not None:
                result_document.close()
            for document in sources.values():
                document.close()
            temporary_path.unlink(missing_ok=True)
            signed_path.unlink(missing_ok=True)

    @staticmethod
    def _required_asset(value: Any, label: str) -> Path:
        path = Path(str(value or ""))
        if not path.exists():
            raise FileNotFoundError(f"No se encontro {label}: {path}")
        return path

    @staticmethod
    def _apply_true_redactions(page: fitz.Page, items: list[dict[str, Any]]) -> None:
        """Delete text, pixels, vector art, annotations and fields below each redaction."""
        rects = [_page_rect(page, item) for item in items]
        document = page.parent
        for widget in list(page.widgets() or []):
            if any(widget.rect.intersects(rect) for rect in rects):
                # AcroForm keeps a reference to the field, so its value is cleared as well.
                parent_kind, parent = document.xref_get_key(widget.xref, "Parent")
                owners = [widget.xref] + ([int(parent.split()[0])] if parent_kind == "xref" else [])
                for owner in owners:
                    for key in ("V", "DV", "AP", "RV"):
                        if document.xref_get_key(owner, key)[0] != "null":
                            document.xref_set_key(owner, key, "null")
                page.delete_widget(widget)
        for xref in [annot.xref for annot in page.annots() or []]:
            annot = page.load_annot(xref)
            if any(annot.rect.intersects(rect) for rect in rects):
                page.delete_annot(annot)

        graphics = fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED
        for drawing in page.get_drawings():
            bounds = drawing["rect"] + (-0.01, -0.01, 0.01, 0.01)
            # Simple frames and backgrounds carry no information. A detailed path that is only
            # partly covered (outlined text, a chart) has to go entirely.
            detailed = len(drawing["items"]) > 8 or any(shape[0] == "c" for shape in drawing["items"])
            if detailed and any(bounds.intersects(rect) and bounds not in rect for rect in rects):
                graphics = fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED
                break
        for item, rect in zip(items, rects):
            page.add_redact_annot(rect, fill=_hex_color((item.get("style") or {}).get("fill"), (1, 1, 1)), cross_out=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=graphics)

    @staticmethod
    def _extract_placed_image(document: fitz.Document, info: dict[str, Any]) -> bytes:
        """Return the image as it looks on the page, with its mask, rotation and mirroring applied."""
        from PIL import Image

        xref = int(info["xref"])
        pixmap = fitz.Pixmap(document, xref)
        if pixmap.colorspace is None or pixmap.colorspace.n != 3:
            pixmap = fitz.Pixmap(fitz.csRGB, pixmap)
        mask_kind, mask = document.xref_get_key(xref, "SMask")
        if mask_kind == "xref":
            if pixmap.alpha:
                pixmap = fitz.Pixmap(pixmap, 0)
            mask_pixmap = fitz.Pixmap(document, int(mask.split()[0]))
            if (mask_pixmap.width, mask_pixmap.height) == (pixmap.width, pixmap.height):
                pixmap = fitz.Pixmap(pixmap, mask_pixmap)
        matrix = fitz.Matrix(info["transform"])
        if matrix.a > 0 and matrix.d > 0 and abs(matrix.b) < 0.01 and abs(matrix.c) < 0.01:
            return pixmap.tobytes("png")
        box = fitz.Rect(info["bbox"])
        scale = max(pixmap.width / max(1.0, math.hypot(matrix.a, matrix.b)), pixmap.height / max(1.0, math.hypot(matrix.c, matrix.d)))
        scale = min(scale, 6000 / max(box.width, box.height))
        size = (max(1, round(box.width * scale)), max(1, round(box.height * scale)))
        # Output pixel -> page point -> unit square -> source pixel.
        inverse = fitz.Matrix(box.width / size[0], 0, 0, box.height / size[1], box.x0, box.y0) * ~matrix * fitz.Matrix(pixmap.width, pixmap.height)
        with Image.open(io.BytesIO(pixmap.tobytes("png"))) as source:
            placed = source.convert("RGBA").transform(
                size, Image.Transform.AFFINE,
                (inverse.a, inverse.c, inverse.e, inverse.b, inverse.d, inverse.f), Image.Resampling.BICUBIC,
            )
        buffer = io.BytesIO()
        placed.save(buffer, format="PNG")
        return buffer.getvalue()

    def _remove_edited_images(self, page: fitz.Page, items: list[dict[str, Any]]) -> dict[int, bytes]:
        """Remove the selected image instances from the page and return the ones that only move."""
        extracted: dict[int, bytes] = {}
        if not items:
            return extracted
        document = page.parent
        page.clean_contents()
        placed = page.get_image_info(xrefs=True)
        resources = page.get_images(full=True)
        names = {int(entry[0]): str(entry[7]) for entry in resources if int(entry[9]) == 0}
        stream_edits: dict[str, set[int]] = {}
        by_area: list[fitz.Rect] = []
        for item in items:
            payload = item.get("payload") or {}
            original = _rect({"bounds": payload["original_bounds"]})
            match = next((index for index, info in enumerate(placed) if _same_rect(fitz.Rect(info["bbox"]), original, 1.5)), None)
            if match is None:
                raise ValueError("No se encontró la imagen original que se quiere modificar.")
            info = placed[match]
            action = str(payload.get("action", "move"))
            if action == "replace":
                self._required_asset(payload.get("path"), "la imagen")
            elif action == "move":
                if not info["xref"]:
                    raise ValueError("Esta imagen está incrustada en la página y no se puede mover. Puedes reemplazarla o eliminarla.")
                extracted[id(item)] = self._extract_placed_image(document, info)
            elif action != "delete":
                raise ValueError(f"Acción de imagen no compatible: {action}")
            name = names.get(int(info["xref"]))
            drawn = [index for index, other in enumerate(placed) if other["xref"] == info["xref"]]
            if name and page.read_contents().count(f"/{name} Do".encode()) == len(drawn):
                stream_edits.setdefault(name, set()).add(drawn.index(match))
            else:
                by_area.append(original)
        if stream_edits:
            content = page.read_contents()
            for name, occurrences in stream_edits.items():
                counter = iter(range(content.count(f"/{name} Do".encode())))
                content = re.sub(rb"/" + re.escape(name.encode()) + rb" Do\b", lambda found: b"" if next(counter) in occurrences else found.group(), content)
            document.update_stream(page.get_contents()[0], content)
            page.clean_contents()
        for rect in by_area:
            # Images nested in form objects or inline in the stream have no removable name.
            page.add_redact_annot(rect + (0.5, 0.5, -0.5, -0.5), fill=None, cross_out=False)
        if by_area:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE, graphics=fitz.PDF_REDACT_LINE_ART_NONE, text=fitz.PDF_REDACT_TEXT_NONE)
        return extracted

    def _insert_edited_image(self, page: fitz.Page, item: dict[str, Any], original: bytes | None) -> None:
        payload = item.get("payload") or {}
        action = str(payload.get("action", "move"))
        if action == "replace":
            page.insert_image(_page_rect(page, item), filename=str(payload["path"]), keep_proportion=bool(payload.get("keep_proportion", True)))
        elif action == "move" and original is not None:
            page.insert_image(_page_rect(page, item), stream=original, keep_proportion=False)

    @staticmethod
    def _insert_rotated_image(page: fitz.Page, rect: fitz.Rect, path: Path, angle: float, keep_proportion: bool) -> None:
        """Rotate clockwise around the centre of the box, as the editor preview does."""
        from PIL import Image, ImageOps

        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
        width, height = rect.width, rect.height
        if keep_proportion:
            factor = min(width / image.width, height / image.height)
            width, height = image.width * factor, image.height * factor
        else:
            image = image.resize((image.width, max(1, round(image.width * height / width))))
        rotated = image.rotate(-angle, expand=True, resample=Image.Resampling.BICUBIC)
        radians = math.radians(angle)
        half_width = (width * abs(math.cos(radians)) + height * abs(math.sin(radians))) / 2
        half_height = (width * abs(math.sin(radians)) + height * abs(math.cos(radians))) / 2
        center = (rect.tl + rect.br) / 2
        buffer = io.BytesIO()
        rotated.save(buffer, format="PNG")
        page.insert_image(
            fitz.Rect(center.x - half_width, center.y - half_height, center.x + half_width, center.y + half_height),
            stream=buffer.getvalue(), keep_proportion=False,
        )

    def _apply_object(self, page: fitz.Page, item: dict[str, Any], font_source: fitz.Document | None = None, allow_font_fallback: bool = False,
                      text_editor: PageTextEditor | None = None, scanned: bool = False) -> None:
        item_type = str(item.get("type", ""))
        style = item.get("style") or {}
        payload = item.get("payload") or {}
        rect = _page_rect(page, item)
        color = _hex_color(style.get("color"), (0, 0, 0))
        fill = _hex_color(style.get("fill"), (1, 1, 1))
        opacity = min(1.0, max(0.0, float(style.get("opacity", 1))))
        width = max(0.25, float(style.get("stroke_width", 1.5)))
        # Positive angles turn clockwise, like CSS. fitz matrices use the opposite sign.
        angle = float(item.get("rotation") or 0) % 360
        center = (rect.tl + rect.br) / 2
        morph = (center, fitz.Matrix(-angle)) if angle else None

        if item_type in {"text", "edit_text", "replace_text", "stamp"}:
            runs = payload.get("runs")
            if item_type in {"edit_text", "replace_text"} and not str(payload.get("text", "")).strip():
                return
            if (item_type == "edit_text" and isinstance(runs, list) and runs and "original_runs" in payload
                    and all(isinstance(run, dict) for run in runs)
                    and "".join(str(run.get("text", "")) for run in runs) == str(payload.get("text", ""))):
                if text_editor is not None and not needs_shaping(str(payload.get("text", ""))):
                    text_editor.allow_substitutes = allow_font_fallback
                    text_editor.write(item, rect, runs, opacity=opacity, alignment=str(style.get("align", "left")), scanned=scanned)
                    return
                if text_editor is not None:
                    text_editor.warnings.append(make_warning(page.number + 1, item.get("id"), "complex_script",
                                                             "El texto usa una escritura que une o reordena sus letras. Revisa el resultado, porque su espaciado puede cambiar."))
                original_runs = payload["original_runs"] if isinstance(payload["original_runs"], list) else []
                baselines = _run_baselines(original_runs)
                original_bounds = payload.get("original_bounds")
                first_baseline = line_pitch = None
                if baselines and original_bounds:
                    first_baseline = baselines[0] + rect.y0 - _union(original_bounds).y0
                if len(baselines) > 1:
                    # Text that was made larger or smaller keeps the same proportion between lines.
                    largest = [max((float(run.get("size") or 11) for run in group if str(run.get("text", "")).strip()), default=11.0) for group in (runs, original_runs)]
                    line_pitch = (baselines[-1] - baselines[0]) / (len(baselines) - 1) * largest[0] / largest[1]
                self._insert_rich_text(page, rect, runs, font_source, opacity, allow_font_fallback, str(style.get("align", "left")), first_baseline, line_pitch)
                return
            text = str(payload.get("text", ""))
            font_size = max(4.0, float(style.get("font_size", 14)))
            alignments = {"left": fitz.TEXT_ALIGN_LEFT, "center": fitz.TEXT_ALIGN_CENTER, "right": fitz.TEXT_ALIGN_RIGHT}
            origin = payload.get("original_origin")
            original = str(payload.get("original_text", ""))
            if item_type == "edit_text" and origin and original and "\n" not in text and "\n" not in original:
                font_name = str(style.get("font_name", "helv"))
                reference_width = fitz.get_text_length(original, fontname=font_name, fontsize=font_size)
                original_bounds = (payload.get("original_bounds") or [item.get("bounds")])[0]
                horizontal_scale = float(original_bounds["width"]) / reference_width if reference_width else 1
                point = fitz.Point(rect.x0, rect.y0 + float(origin[1]) - float(original_bounds["y"]))
                page.insert_text(point, text, fontsize=font_size, fontname=font_name, color=color,
                                 fill_opacity=opacity, morph=(point, fitz.Matrix(horizontal_scale, 1)))
                return
            if item_type in {"edit_text", "replace_text"}:
                rect = fitz.Rect(rect.x0, rect.y0, rect.x1 + font_size * 0.5, rect.y1 + font_size * 0.5)
            font_name = str(style.get("font_name", "helv"))
            font_file = style.get("font_file")
            if not font_file and any(ord(character) > 255 for character in text):
                # The base PDF fonts only cover Latin-1.
                fallback = _fallback_font_path("bo" in font_name or font_name.endswith("bi"), font_name.endswith(("it", "bi")))
                if fallback and not _lacks_glyphs(fitz.Font(fontfile=str(fallback)), text):
                    font_name, font_file = f"everend-{fallback.stem}", str(fallback)
                else:
                    # The font bundled with PyMuPDF covers Chinese, Japanese and Korean.
                    font_name = "everend-universal"
                    page.insert_font(fontname=font_name, fontbuffer=fitz.Font("cjk").buffer)

            def write(box: fitz.Rect, size: float) -> float:
                return page.insert_textbox(
                    box, text, fontsize=size, fontname=font_name, fontfile=font_file, color=color, fill_opacity=opacity,
                    align=alignments.get(str(style.get("align", "left")), fitz.TEXT_ALIGN_LEFT), morph=morph, overlay=True,
                )

            if item_type == "stamp":
                if payload.get("border"):
                    page.draw_rect(rect, color=color, width=width, stroke_opacity=opacity, morph=morph)
                while True:
                    # Two line heights absorb the ascender and descender of any base font.
                    lines = text.count("\n") + 1
                    top = max(0.0, (rect.height - font_size * 1.4 * lines) / 2)
                    result = write(fitz.Rect(rect.x0 + width, rect.y0 + top, rect.x1 - width, rect.y1), font_size)
                    if result >= 0 or font_size <= 4:
                        break
                    font_size = max(4.0, font_size * 0.9)
            else:
                result = write(rect, font_size)
                if result < 0 and item_type == "text":
                    # The editor shows overflowing text, so the box grows downwards to match.
                    result = write(fitz.Rect(rect.x0, rect.y0, rect.x1, max(rect.y1, page.cropbox.height)), font_size)
            if result < 0:
                raise ValueError(f"El texto «{text[:40]}» no cabe en su cuadro. Amplía el cuadro o reduce la fuente.")
            return

        if item_type in {"image", "signature_visual"}:
            image_path = self._required_asset(payload.get("path"), "la imagen")
            keep_proportion = bool(payload.get("keep_proportion", True))
            if angle:
                self._insert_rotated_image(page, rect, image_path, angle, keep_proportion)
            else:
                page.insert_image(rect, filename=str(image_path), keep_proportion=keep_proportion, overlay=True)
            return

        if item_type in {"highlight", "underline", "strikeout"}:
            annotation = {
                "highlight": page.add_highlight_annot,
                "underline": page.add_underline_annot,
                "strikeout": page.add_strikeout_annot,
            }[item_type](self._annotation_quads(rect, payload))
            annotation.set_colors(stroke=color)
            annotation.set_opacity(opacity)
            annotation.update()
            return

        if item_type == "note":
            annotation = page.add_text_annot(rect.tl, str(payload.get("text", "Nota")))
            annotation.set_opacity(opacity)
            annotation.update()
            return

        if item_type == "link":
            uri = str(payload.get("url", "")).strip()
            if not uri.lower().startswith(("https://", "http://", "mailto:")):
                raise ValueError("Los enlaces deben usar http, https o mailto.")
            page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": uri})
            return

        if item_type == "ink":
            points = [fitz.Point(float(point[0]), float(point[1])) for point in payload.get("points", [])]
            if len(points) >= 2:
                if isinstance(payload.get("original_bounds"), dict):
                    transform = self._box_matrix(payload["original_bounds"], rect)
                    points = [point * transform for point in points]
                elif page.rotation:
                    # Drafts without original_bounds stored the points as seen on the rotated page.
                    points = [point * page.derotation_matrix for point in points]
                shape = page.new_shape()
                shape.draw_polyline(points)
                shape.finish(color=color, width=width, stroke_opacity=opacity, morph=morph, closePath=False, lineCap=1)
                shape.commit(overlay=True)
            return

        if item_type == "shape":
            shape_kind = str(payload.get("shape", "rectangle"))
            start, end = fitz.Point(rect.tl), fitz.Point(rect.br)
            if payload.get("flip_x"):
                start.x, end.x = end.x, start.x
            if payload.get("flip_y"):
                start.y, end.y = end.y, start.y
            shape = page.new_shape()
            if shape_kind == "ellipse":
                shape.draw_oval(rect)
            elif shape_kind in {"line", "arrow"}:
                shape.draw_line(start, end)
            else:
                shape.draw_rect(rect)
            shape.finish(
                color=color,
                fill=fill if bool(style.get("filled", False)) else None,
                width=width,
                stroke_opacity=opacity,
                fill_opacity=opacity,
                morph=morph,
            )
            shape.commit(overlay=True)
            if shape_kind == "arrow":
                if morph:
                    turn = fitz.Matrix(1, 0, 0, 1, -center.x, -center.y) * fitz.Matrix(angle) * fitz.Matrix(1, 0, 0, 1, center.x, center.y)
                    start, end = start * turn, end * turn
                annotation = page.add_line_annot(start, end)
                annotation.set_border(width=width)
                annotation.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
                annotation.set_colors(stroke=color)
                annotation.update(opacity=opacity)
            return

        if item_type == "form_field":
            self._upsert_form_field(page, rect, payload)

    @staticmethod
    def _box_matrix(original: dict[str, Any], rect: fitz.Rect) -> fitz.Matrix:
        """Map coordinates captured inside the original box to its moved or resized version."""
        source = _rect({"bounds": original})
        scale_x, scale_y = rect.width / source.width, rect.height / source.height
        return fitz.Matrix(scale_x, 0, 0, scale_y, rect.x0 - source.x0 * scale_x, rect.y0 - source.y0 * scale_y)

    @staticmethod
    def _annotation_quads(rect: fitz.Rect, payload: dict[str, Any]) -> list[fitz.Quad]:
        """One quad per marked line. Objects without line rectangles mark their whole box."""
        lines = payload.get("rects")
        if not lines:
            return [rect.quad]
        transform = PDFEditorProcessor._box_matrix(payload["original_bounds"], rect) if payload.get("original_bounds") else fitz.Identity
        return [(_rect({"bounds": line}) * transform).quad for line in lines]

    @staticmethod
    def _insert_rich_text(page: fitz.Page, rect: fitz.Rect, runs: list[dict[str, Any]], source: fitz.Document | None, opacity: float, allow_fallback: bool = False, alignment: str = "left",
                          first_baseline: float | None = None, line_pitch: float | None = None) -> None:
        archive = fitz.Archive()
        faces: dict[int, tuple[str, fitz.Font]] = {}
        rules: list[str] = []
        content: list[str] = []
        for run in runs:
            text = str(run.get("text", ""))
            if not text:
                continue
            xref = run.get("font_xref")
            family = ""
            font: fitz.Font | None = None
            font_error = ""
            if xref:
                xref = int(xref)
                if xref not in faces:
                    try:
                        if source is None:
                            raise ValueError("no se encuentra el PDF de origen")
                        _, extension, _, data = source.extract_font(xref)
                        if not data or extension not in {"ttf", "otf"}:
                            raise ValueError("la fuente no está incrustada o no es compatible")
                        candidate = fitz.Font(fontbuffer=data)
                        family_name = f"pdfsource{xref}"
                        filename = f"{family_name}.{extension}"
                        archive.add((data, filename))
                        rules.append(f"@font-face {{ font-family: {family_name}; src: url({filename}); }}")
                        faces[xref] = (family_name, candidate)
                    except Exception as exc:
                        font_error = str(exc)
                        standard = _standard_font(str(run.get("font", "")))
                        if standard is not None:
                            family_name = f"pdfstandard{xref}"
                            archive.add((standard.buffer, f"{family_name}.cff"))
                            rules.append(f"@font-face {{ font-family: {family_name}; src: url({family_name}.cff); }}")
                            faces[xref] = (family_name, standard)
                if xref in faces:
                    family, font = faces[xref]
            else:
                font_error = "la fuente no está incrustada"
            missing = sorted({ch for ch in text if not ch.isspace() and (font is None or not font.has_glyph(ord(ch)))})
            if font is None or missing:
                if not allow_fallback:
                    detail = f"caracteres no disponibles: {''.join(missing)}" if font else font_error
                    raise ValueError(f"No se puede usar la fuente original {run.get('font', '')}: {detail}. Activa 'Permitir fuente alternativa' para exportar.")
                flags = int(run.get("flags") or 0)
                bold, italic = bool(flags & 16), bool(flags & 2)
                fallback_path = _fallback_font_path(bold, italic)
                if fallback_path is None:
                    raise ValueError("No se encontró una fuente alternativa instalada para el texto editado.")
                fallback_key = -(1 + int(bold) + 2 * int(italic))
                if fallback_key not in faces:
                    data = fallback_path.read_bytes()
                    fallback_font = fitz.Font(fontbuffer=data)
                    family_name = f"pdffallback{-fallback_key}"
                    filename = f"{family_name}.ttf"
                    archive.add((data, filename))
                    rules.append(f"@font-face {{ font-family: {family_name}; src: url({filename}); }}")
                    faces[fallback_key] = (family_name, fallback_font)
                if _lacks_glyphs(faces[fallback_key][1], text):
                    fallback_key = 0
                    if fallback_key not in faces:
                        universal = fitz.Font("cjk")
                        archive.add((universal.buffer, "pdfuniversal.ttf"))
                        rules.append("@font-face { font-family: pdfuniversal; src: url(pdfuniversal.ttf); }")
                        faces[fallback_key] = ("pdfuniversal", universal)
                family, font = faces[fallback_key]
                unsupported = sorted({ch for ch in text if not ch.isspace() and not font.has_glyph(ord(ch))})
                if unsupported:
                    raise ValueError(f"La fuente alternativa tampoco contiene estos caracteres: {''.join(unsupported)}")
            size = max(4.0, float(run.get("size") or 11))
            color = int(run.get("color") or 0) & 0xffffff
            escaped = html.escape(text).replace("\n", "<br>")
            content.append(f'<span style="font-family:{family};font-size:{size}pt;color:#{color:06x}">{escaped}</span>')
        alignment = alignment if alignment in {"left", "center", "right", "justify"} else "left"
        line_height = f"{line_pitch:.3f}pt" if line_pitch else "1.1"
        css = "\n".join(rules) + f"\nbody, div {{ margin: 0; padding: 0; line-height: {line_height}; text-align: {alignment}; }}"
        markup = "<div>" + "".join(content) + "</div>"
        if first_baseline is not None:
            # The box clips its content, and accented capitals rise above the first line.
            headroom = max((float(run.get("size") or 11) for run in runs), default=11.0)
            css += f"\nbody {{ padding-top: {headroom:.2f}pt; }}"
            # The baseline depends on the metrics of each font, so it is measured on a scratch
            # page and the box is moved by the difference.
            with fitz.open() as scratch:
                trial = scratch.new_page(width=max(page.cropbox.width, rect.x1 + 10), height=rect.y1 + 3000)
                trial.insert_htmlbox(fitz.Rect(rect.x0, rect.y0, rect.x1, rect.y1 + 2900), markup, css=css, archive=archive, scale_low=1)
                written = _run_baselines([
                    span for block in trial.get_text("dict", flags=0)["blocks"] for line in block.get("lines", []) for span in line["spans"]
                ])
            if written:
                shift = first_baseline - written[0]
                if written[-1] + shift > rect.y1 + 0.5:
                    raise ValueError("El texto editado no cabe en el párrafo. Reduce el texto o amplía su cuadro.")
                rect = fitz.Rect(rect.x0, rect.y0 + shift, rect.x1, rect.y1 + shift + 2 * (line_pitch or 0) + 100)
        spare, _ = page.insert_htmlbox(rect, markup, css=css, archive=archive, scale_low=1, opacity=opacity)
        if spare < 0:
            raise ValueError("El texto editado no cabe en el párrafo. Reduce el texto o amplía su cuadro.")

    @staticmethod
    def _upsert_form_field(page: fitz.Page, rect: fitz.Rect, payload: dict[str, Any]) -> None:
        if payload.get("existing"):
            name = str(payload.get("name", ""))
            widget = next((item for item in (page.widgets() or []) if item.field_name == name), None)
            if widget is None:
                raise ValueError(f"No se encontro el campo de formulario existente: {name}")
            value = payload.get("value", "")
            flags = widget.field_flags
            flags = flags | fitz.PDF_FIELD_IS_REQUIRED if payload.get("required") else flags & ~fitz.PDF_FIELD_IS_REQUIRED
            flags = flags | fitz.PDF_FIELD_IS_READ_ONLY if payload.get("read_only") else flags & ~fitz.PDF_FIELD_IS_READ_ONLY
            help_text = str(payload.get("help") or payload.get("tooltip") or widget.field_label or "")
            if widget.rect == rect and widget.field_value == value and widget.field_flags == flags and (widget.field_label or "") == help_text:
                return
            widget.rect = rect
            widget.field_value = value
            widget.field_flags = flags
            widget.field_label = help_text
            widget.update()
            return
        widget = fitz.Widget()
        widget.rect = rect
        widget.field_name = str(payload.get("name") or f"field-{page.number}-{len(list(page.widgets() or [])) + 1}")
        widget.field_label = str(payload.get("tooltip") or payload.get("help") or widget.field_name)
        form_type = str(payload.get("field_type", "text"))
        widget.field_type = {
            "text": fitz.PDF_WIDGET_TYPE_TEXT,
            "multiline": fitz.PDF_WIDGET_TYPE_TEXT,
            "checkbox": fitz.PDF_WIDGET_TYPE_CHECKBOX,
            "radio": fitz.PDF_WIDGET_TYPE_RADIOBUTTON,
            "combo": fitz.PDF_WIDGET_TYPE_COMBOBOX,
            "list": fitz.PDF_WIDGET_TYPE_LISTBOX,
            "signature": fitz.PDF_WIDGET_TYPE_SIGNATURE,
        }.get(form_type, fitz.PDF_WIDGET_TYPE_TEXT)
        widget.field_value = payload.get("value", "")
        if form_type == "multiline":
            widget.field_flags |= fitz.PDF_TX_FIELD_IS_MULTILINE
        if payload.get("required"):
            widget.field_flags |= fitz.PDF_FIELD_IS_REQUIRED
        if payload.get("read_only"):
            widget.field_flags |= fitz.PDF_FIELD_IS_READ_ONLY
        options = payload.get("options") or []
        if options and form_type in {"combo", "list"}:
            widget.choice_values = [str(option) for option in options]
        page.add_widget(widget)

    @staticmethod
    def _edit_annotations(page: fitz.Page, items: list[dict[str, Any]], source: fitz.Document | None, source_index: int) -> None:
        """Change or delete annotations that the source page already had. The rest are not touched."""
        document = page.parent
        originals = [annot.xref for annot in source[source_index].annots() or []] if source is not None else []
        copies = [annot.xref for annot in page.annots() or []]
        targets: list[tuple[dict[str, Any], int]] = []
        for item in items:
            payload = item.get("payload") or {}
            xref = int(payload.get("xref") or 0)
            if xref not in originals or len(copies) != len(originals):
                raise ValueError(f"No se encontró en la página {page.number + 1} la anotación que se quiere modificar.")
            targets.append((payload, copies[originals.index(xref)]))
        for payload, xref in targets:
            action = str(payload.get("action", "update"))
            if action not in {"update", "delete"}:
                raise ValueError(f"Acción de anotación no compatible: {action}")
            if xref not in [annot.xref for annot in page.annots() or []]:
                continue  # A reply goes away with the annotation it answers.
            annot = page.load_annot(xref)
            if action == "delete":
                page.delete_annot(annot)
                continue
            kind = annot.type[1]
            color = _hex_color(payload.get("color")) if "color" in payload else None
            if color is not None and kind not in COLORABLE_ANNOTATIONS:
                raise ValueError(f"No se puede cambiar el color de una anotación de tipo {kind}.")
            if "text" in payload:
                annot.set_info(content=str(payload["text"] or ""))
                # The formatted copy of the text would otherwise keep showing the old one.
                document.xref_set_key(xref, "RC", "null")
            if kind == "FreeText":
                if color is not None:
                    document.xref_set_key(xref, "DS", "null")
                annot.update(text_color=color)
            elif color is not None:
                annot.set_colors(stroke=color)
                annot.update()

    @staticmethod
    def _set_outline(target: fitz.Document, entries: list[list[Any]]) -> None:
        """Write the outline. A level may only be one deeper than the previous one, also after removing pages."""
        previous = 0
        for entry in entries:
            entry[0] = previous = max(1, min(int(entry[0]), previous + 1))
        if entries:
            target.set_toc(entries)

    @staticmethod
    def _restore_table_of_contents(source: fitz.Document, target: fitz.Document, mapping: dict[int, int]) -> None:
        mapped: list[list[Any]] = []
        for level, title, source_page in source.get_toc(simple=True):
            source_index = int(source_page) - 1
            if source_page < 1:
                mapped.append([level, title, -1])  # A heading that only groups others.
            elif source_index in mapping:
                mapped.append([level, title, mapping[source_index] + 1])
        PDFEditorProcessor._set_outline(target, mapped)

    @staticmethod
    def _write_bookmarks(target: fitz.Document, bookmarks: list[dict[str, Any]], page_ids: list[str]) -> None:
        entries: list[list[Any]] = []
        for bookmark in bookmarks:
            title = str(bookmark.get("title") or "").strip()
            page_id = bookmark.get("page_id")
            if not title or (page_id and str(page_id) not in page_ids):
                continue
            entries.append([int(bookmark.get("level") or 1), title, page_ids.index(str(page_id)) + 1 if page_id else -1])
        PDFEditorProcessor._set_outline(target, entries)

    @staticmethod
    def _apply_document_operations(document: fitz.Document, operations: dict[str, Any]) -> None:
        metadata = operations.get("metadata")
        if isinstance(metadata, dict):
            current = dict(document.metadata or {})
            current.update({key: "" if value is None else str(value) for key, value in metadata.items() if key in current})
            document.set_metadata(current)

        watermark = str(operations.get("watermark", "")).strip()
        header = str(operations.get("header", "")).strip()
        footer = str(operations.get("footer", "")).strip()
        page_numbers = bool(operations.get("page_numbers"))
        for index, page in enumerate(document):
            # Measured on the page as it is read, so turned pages keep their header at the top.
            page_width, page_height = page.rect.width, page.rect.height

            def write(rect: fitz.Rect, text: str, page: fitz.Page = page, **options: Any) -> None:
                box = (rect * page.derotation_matrix).normalize()
                page.insert_textbox(box, text, align=fitz.TEXT_ALIGN_CENTER, rotate=page.rotation, overlay=True, **options)

            if watermark:
                # Text that does not fit is not written at all, so long watermarks shrink to one line.
                size = max(8.0, min(42.0, 42.0 * (page_width - 80) / max(1.0, fitz.get_text_length(watermark, fontsize=42))))
                write(
                    fitz.Rect(36, page_height / 2 - 42, page_width - 36, page_height / 2 + 42), watermark,
                    fontsize=size, color=(0.65, 0.65, 0.65), fill_opacity=0.22,
                )
            if header:
                write(fitz.Rect(36, 18, page_width - 36, 44), header, fontsize=9)
            footer_text = footer
            if page_numbers:
                number = f"{index + 1} / {document.page_count}"
                footer_text = f"{footer_text}  {number}".strip()
            if footer_text:
                write(fitz.Rect(36, page_height - 36, page_width - 36, page_height - 14), footer_text, fontsize=9)

    @staticmethod
    def _change_kind(document: fitz.Document, input_path: Path, manifest: dict[str, Any]) -> str:
        """Tell whether the manifest changes nothing ("none"), only fills in fields ("values") or edits the PDF."""
        if (manifest.get("export_options") or {}).get("encryption"):
            return "edited"
        kind = "none"
        pages = list(manifest.get("pages") or [])
        if pages and len(pages) != document.page_count:
            return "edited"
        for index, page_spec in enumerate(pages):
            if str(page_spec.get("kind", "source")) != "source":
                return "edited"
            source_path = Path(str(page_spec.get("source_path") or input_path)).resolve()
            if source_path != input_path.resolve() or int(page_spec.get("source_index", -1)) != index:
                return "edited"
            if int(page_spec.get("rotation", document[index].rotation)) % 360 != document[index].rotation:
                return "edited"
            if page_spec.get("crop"):
                return "edited"

        widgets: dict[str, fitz.Widget] = {}
        for page in document:
            widgets.update({widget.field_name or "": widget for widget in (page.widgets() or [])})
        for item in manifest.get("objects") or []:
            if _is_unchanged_edit(item):
                continue
            payload = item.get("payload") or {}
            if item.get("type") != "form_field" or not payload.get("existing"):
                return "edited"
            widget = widgets.get(str(payload.get("name", "")))
            if widget is None:
                return "edited"
            # Fields without area, such as invisible signatures, are listed with a minimum size.
            if _rect(item) != _rect(_bounds(widget.rect)):
                return "edited"
            if bool(widget.field_flags & fitz.PDF_FIELD_IS_REQUIRED) != bool(payload.get("required")):
                return "edited"
            if bool(widget.field_flags & fitz.PDF_FIELD_IS_READ_ONLY) != bool(payload.get("read_only")):
                return "edited"
            if str(widget.field_label or "") != str(payload.get("help", "") or ""):
                return "edited"
            if str(widget.field_value or "") != str(payload.get("value", "") or ""):
                kind = "values"

        operations = manifest.get("document_operations") or {}
        if any(operations.get(key) for key in ("watermark", "header", "footer", "page_numbers")) or operations.get("bookmarks") is not None:
            return "edited"
        requested_metadata = operations.get("metadata")
        if isinstance(requested_metadata, dict):
            current_metadata = document.metadata or {}
            if any(str(current_metadata.get(key, "")) != str(value or "") for key, value in requested_metadata.items()):
                return "edited"
        options = manifest.get("export_options") or {}
        return "edited" if options.get("flatten_forms") or options.get("flatten_annotations") else kind

    def _keep_signatures(
        self, document: fitz.Document, input_path: Path, manifest: dict[str, Any], password: str, present: list[dict[str, Any]], workspace: Path, signing: bool,
    ) -> Path | None:
        """File that can be delivered, or signed, without rewriting the original. None when it has to be rewritten."""
        kind = self._change_kind(document, input_path, manifest)
        encrypted = bool((document.metadata or {}).get("encryption"))
        if kind == "none":
            # Without signatures to protect, a copy is still optimized and loses its password, as announced.
            return input_path if present or (signing and not encrypted) else None
        if kind != "values" or not present:
            return None
        filled = workspace.with_name(f"{workspace.stem}-filled.pdf")
        try:
            shutil.copyfile(input_path, filled)
            names: set[str] = set()
            with _open_pdf(filled, password) as copy:
                for index, page in enumerate(copy):
                    for item in manifest.get("objects") or []:
                        if item.get("type") != "form_field" or item.get("page_id") != str(manifest["pages"][index].get("id")):
                            continue
                        payload = item["payload"]
                        widget = next((entry for entry in page.widgets() or [] if entry.field_name == payload.get("name")), None)
                        if widget is not None and str(widget.field_value or "") != str(payload.get("value", "") or ""):
                            names.add(str(payload["name"]))
                            self._upsert_form_field(page, _rect(item), payload)
                copy.save(str(filled), incremental=True, encryption=fitz.PDF_ENCRYPT_KEEP)
            pdf_signature.write_form_values(input_path, filled, workspace, names, password)
            if pdf_signature.worsened(present, pdf_signature.inspect_signatures(workspace, password)):
                return None
        except Exception:  # noqa: BLE001 - unusual forms are exported the normal way, which asks first
            return None
        finally:
            filled.unlink(missing_ok=True)
        return workspace

    @staticmethod
    def _imported_signatures(input_path: Path, manifest: dict[str, Any]) -> list[dict[str, Any]]:
        """Signatures of other PDFs whose pages are inserted. They never survive the copy."""
        found: list[dict[str, Any]] = []
        seen = {input_path.resolve()}
        for page in manifest.get("pages") or []:
            path = Path(str(page.get("source_path") or input_path)).resolve()
            if str(page.get("kind", "source")) == "source" and path not in seen:
                seen.add(path)
                found.extend(pdf_signature.inspect_signatures(path, str(page.get("password", ""))))
        return found

    def _take_stamp(self, manifest: dict[str, Any], signature: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], fitz.Document | None]:
        """Turn the drawn signature into the stamp of the digital one, instead of writing it on the page."""
        identifier = signature.get("stamp_object_id")
        item = next((entry for entry in manifest.get("objects") or [] if identifier and entry.get("id") == identifier), None)
        pages = manifest.get("pages") or []
        page_index = next((index for index, page in enumerate(pages) if item and str(page.get("id")) == str(item.get("page_id"))), None)
        if item is None or page_index is None or not signature.get("visible", True):
            return manifest, signature, None
        rect = _rect(item)
        angle = math.radians(float(item.get("rotation") or 0))
        width = rect.width * abs(math.cos(angle)) + rect.height * abs(math.sin(angle))
        height = rect.width * abs(math.sin(angle)) + rect.height * abs(math.cos(angle))
        center = (rect.tl + rect.br) / 2
        stamp = fitz.open()
        self._apply_object(stamp.new_page(width=width, height=height), {
            **item, "bounds": {"x": (width - rect.width) / 2, "y": (height - rect.height) / 2, "width": rect.width, "height": rect.height},
        })
        # Objects are placed on the page before it is cropped, and the signature after.
        crop = pages[page_index].get("crop") or {}
        left, top = max(0.0, float(crop.get("x", 0))), max(0.0, float(crop.get("y", 0)))
        box = {"x": center.x - width / 2 - left, "y": center.y - height / 2 - top, "width": width, "height": height}
        remaining = {**manifest, "objects": [entry for entry in manifest["objects"] if entry is not item]}
        return remaining, {**signature, "page_index": page_index, "box": box}, stamp

    def check_signatures(self, input_path: Path, manifest: dict[str, Any], password: str = "", signature: dict[str, Any] | None = None) -> dict[str, Any]:
        """Tell, before exporting, which signatures the changes invalidate and how the copy can be signed."""
        with _open_pdf(input_path, password) as document, tempfile.TemporaryDirectory(prefix="everend-signatures-") as workspace:
            if signature and signature.get("stamp_object_id"):
                manifest = {**manifest, "objects": [item for item in manifest.get("objects") or [] if item.get("id") != signature["stamp_object_id"]]}
            present = pdf_signature.inspect_signatures(input_path, password)
            kept = bool(present) and self._keep_signatures(document, input_path, manifest, password, present, Path(workspace) / "check.pdf", True) is not None
            levels = {item["certification"] for item in present if kept and item["status"] in pdf_signature.SOUND}
            return {
                "kept": present if kept else [],
                "affected": ([] if kept else present) + self._imported_signatures(input_path, manifest),
                "can_sign": "no_changes" not in levels,
                "can_add_stamp": not levels - {None},
            }

    @staticmethod
    def _report(callback: ProgressCallback | None, value: int) -> None:
        if callback:
            callback(value)
