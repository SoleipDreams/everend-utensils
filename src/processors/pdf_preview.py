"""Picture of one page as the export would leave it, without writing any file.

The page goes through the same steps as in `PDFEditorProcessor.export`. Opened documents stay in memory
between previews, because reading a large file again would take longer than drawing the page.
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from PIL import Image

from . import pdf_signature
from .pdf_editor_processor import PDFEditorProcessor, _bounds, _open_pdf
from .pdf_image_edit import ImageEditor, expand_scope


MINIMUM_SCALE, MAXIMUM_SCALE = 0.5, 4.0
MAXIMUM_PIXELS = 16_000_000
_OPEN_DOCUMENTS = 3


@dataclass
class _Source:
    """A document in memory, so the file is not locked while the editor is open."""

    document: fitz.Document
    password: str
    stamp: tuple[int, int]
    fingerprint: str
    replies: dict[tuple[Path, int], list[tuple[int, int]]] = field(default_factory=dict)
    fonts: dict[Any, Any] = field(default_factory=dict)  # Measured fonts, which are the slowest part of a text edit.


class PagePreviewer:
    """Draws pages one at a time. PyMuPDF does not support several threads, so neither does this class."""

    def __init__(self) -> None:
        self._sources: OrderedDict[Path, _Source] = OrderedDict()

    def close(self) -> None:
        while self._sources:
            self._sources.popitem()[1].document.close()

    def _source(self, path: Path, password: str) -> _Source:
        path = path.resolve()
        if not path.is_file():
            raise FileNotFoundError(f"No se encontro el archivo: {path}")
        status = path.stat()
        stamp = status.st_mtime_ns, status.st_size
        entry = self._sources.get(path)
        if entry and entry.stamp == stamp and entry.password == password:
            self._sources.move_to_end(path)
            return entry
        data = path.read_bytes()
        opened = _Source(_open_pdf(path, password, data), password, stamp, hashlib.sha256(data).hexdigest())
        if entry:
            self._sources.pop(path).document.close()
        self._sources[path] = opened
        return opened

    def render(self, input_path: Path, page_id: str, manifest: dict[str, Any], scale: float = 1.0, password: str = "") -> dict[str, Any]:
        if int(manifest.get("schema_version", 0)) != 1:
            raise ValueError("Version de manifiesto del editor no compatible.")
        main = self._source(input_path, password)
        expected = str((manifest.get("source") or {}).get("fingerprint", ""))
        if expected and expected != main.fingerprint:
            raise ValueError("El PDF original cambio desde que se abrio el editor.")
        page_specs = list(manifest.get("pages") or []) or [{"id": f"source-{index}", "kind": "source", "source_index": index} for index in range(main.document.page_count)]
        position = next((index for index, spec in enumerate(page_specs) if str(spec.get("id")) == page_id), None)
        if position is None:
            raise ValueError("La página indicada no existe.")
        page_spec = page_specs[position]
        used: dict[Path, _Source] = {input_path.resolve(): main}

        def source(spec: dict[str, Any]) -> _Source | None:
            if str(spec.get("kind", "source")) != "source":
                return None
            path = Path(str(spec.get("source_path") or input_path)).resolve()
            if path not in used:
                used[path] = self._source(path, str(spec.get("password", "")))
            return used[path]

        def origin(identifier: str) -> tuple[fitz.Document, int] | None:
            spec = next((entry for entry in page_specs if str(entry.get("id")) == identifier), {"kind": "blank"})
            found = source(spec)
            return (found.document, int(spec.get("source_index", 0))) if found else None

        processor = PDFEditorProcessor()
        own = source(page_spec)
        export_options = manifest.get("export_options") or {}
        warnings: list[dict[str, Any]] = []
        objects = sorted(manifest.get("objects") or [], key=lambda item: int(item.get("z_index", 0)))
        with fitz.open() as result:
            # A manifest with only this page does not say how many come before it, but the source does.
            result.pages_before = position if len(page_specs) > 1 or own is None else int(page_spec.get("source_index", 0))
            result.pages_in_total = len(page_specs) if len(page_specs) > 1 or own is None else own.document.page_count
            images = ImageEditor(result)
            images.warnings = warnings
            processor._add_page(result, images, page_spec, input_path, lambda path, _: used[path].document, own.replies if own else {})
            removed: set[str] = set()
            if export_options.get("signatures") == "remove":
                removed = set(pdf_signature.remove_signatures(result))
            page_objects = [
                item for item in expand_scope(objects, page_specs, origin) if str(item.get("page_id")) == page_id
                and not (item.get("type") == "form_field" and (item.get("payload") or {}).get("existing") and item["payload"].get("name") in removed)
            ]
            placed = processor._edit_page(result[0], page_spec, page_objects, images, own.document if own else None, export_options, warnings, own.fonts if own else {})
            images.finish()
            processor._crop_page(result[0], page_spec.get("crop"))
            processor._finish_pages(result, manifest)
            width, height, data = _picture(result.reload_page(result[0]), scale)
        for path in [path for path in self._sources if path not in used][: max(0, len(self._sources) - _OPEN_DOCUMENTS)]:
            self._sources.pop(path).document.close()
        return {
            "page_id": page_id,
            "mime": "image/png",
            "data": base64.b64encode(data).decode("ascii"),
            "width": width,
            "height": height,
            "objects": [{"id": identifier, "bounds": _bounds(area), "font_size": size} for identifier, (area, size) in placed.items()],
            "warnings": [entry["message"] for entry in warnings],
            "warning_details": warnings,
        }


def _picture(page: fitz.Page, scale: float) -> tuple[int, int, bytes]:
    scale = min(MAXIMUM_SCALE, max(MINIMUM_SCALE, scale if math.isfinite(scale) else 1.0))
    # Very large pages are drawn at the size that fits in memory, whatever scale was requested.
    scale = min(scale, math.sqrt(MAXIMUM_PIXELS / max(1.0, page.rect.width * page.rect.height)))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csRGB)
    buffer = io.BytesIO()
    # The picture only travels to the window next door, so speed matters more than size.
    Image.frombuffer("RGB", (pixmap.width, pixmap.height), pixmap.samples_mv, "raw", "RGB", pixmap.stride, 1).save(buffer, "PNG", compress_level=1)
    return pixmap.width, pixmap.height, buffer.getvalue()
