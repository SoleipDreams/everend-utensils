"""Non-destructive PDF editor inspection and export pipeline."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from ..core.models import CancellationToken


ProgressCallback = Callable[[int], None]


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
            encrypted = bool(document.needs_pass or (document.metadata or {}).get("encryption"))
            pages: list[dict[str, Any]] = []
            forms: list[dict[str, Any]] = []
            signatures: list[dict[str, Any]] = []
            font_names: set[str] = set()
            image_count = 0
            text_block_count = 0
            for page_index, page in enumerate(document):
                text_blocks: list[dict[str, Any]] = []
                extracted = page.get_text("dict")
                for block in extracted.get("blocks", []):
                    if block.get("type") == 1:
                        image_count += 1
                        continue
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            text = str(span.get("text", ""))
                            if not text.strip():
                                continue
                            font_names.add(str(span.get("font") or "Helvetica"))
                            text_block_count += 1
                            x0, y0, x1, y1 = span["bbox"]
                            text_blocks.append(
                                {
                                    "text": text,
                                    "bounds": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
                                    "font": span.get("font", "Helvetica"),
                                    "size": span.get("size", 11),
                                    "color": span.get("color", 0),
                                }
                            )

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
                    }
                )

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
        token = cancellation_token or CancellationToken()
        if int(manifest.get("schema_version", 0)) != 1:
            raise ValueError("Version de manifiesto del editor no compatible.")
        expected_fingerprint = str(manifest.get("source", {}).get("fingerprint", ""))
        if expected_fingerprint and expected_fingerprint != self.fingerprint(input_path):
            raise ValueError("El PDF original cambio desde que se abrio el editor.")

        output_path = output_path.resolve()
        if output_path == input_path.resolve():
            raise ValueError("El editor no sobrescribe el PDF original. Usa Guardar como.")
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
        try:
            main_document = _open_pdf(input_path, password)
            sources[input_path.resolve()] = main_document
            if signature and signature.get("enabled") and self._can_sign_incrementally(main_document, input_path, manifest):
                token.raise_if_cancelled()
                signature_result = self._sign_pdf(input_path, signed_path, signature)
                with fitz.open(str(signed_path)) as check:
                    page_count = check.page_count
                os.replace(signed_path, output_path)
                self._report(progress_callback, 100)
                return {
                    "output_files": [str(output_path)],
                    "page_count": page_count,
                    "signed": True,
                    "signature": {**signature_result, "incremental": True},
                }
            result_document = fitz.open()
            page_specs = list(manifest.get("pages") or [])
            if not page_specs:
                page_specs = [
                    {"id": f"source-{index}", "kind": "source", "source_index": index}
                    for index in range(main_document.page_count)
                ]

            source_to_result: dict[int, int] = {}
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
                    result_document.insert_pdf(
                        source_document,
                        from_page=source_index,
                        to_page=source_index,
                        links=True,
                        annots=True,
                        widgets=True,
                        join_duplicates=True,
                    )
                    if source_path == input_path.resolve() and source_index not in source_to_result:
                        source_to_result[source_index] = target_index

                page = result_document[target_index]
                if "rotation" in page_spec:
                    page.set_rotation(int(page_spec["rotation"]) % 360)
                crop = page_spec.get("crop")
                if isinstance(crop, dict):
                    page.set_cropbox(_rect(crop))
                self._report(progress_callback, 5 + int(20 * (target_index + 1) / max(1, len(page_specs))))

            self._restore_table_of_contents(main_document, result_document, source_to_result)
            objects = sorted(manifest.get("objects") or [], key=lambda item: int(item.get("z_index", 0)))
            page_index_by_id = {str(spec.get("id")): index for index, spec in enumerate(page_specs)}
            objects_by_page: dict[int, list[dict[str, Any]]] = {}
            for item in objects:
                page_index = page_index_by_id.get(str(item.get("page_id")))
                if page_index is None:
                    continue
                objects_by_page.setdefault(page_index, []).append(item)

            for page_index, page_objects in objects_by_page.items():
                token.raise_if_cancelled()
                page = result_document[page_index]
                replacements: list[dict[str, Any]] = []
                for item in page_objects:
                    if item.get("type") not in {"redaction", "edit_text", "replace_text"}:
                        continue
                    rect = _page_rect(page, item)
                    style = item.get("style") or {}
                    page.add_redact_annot(rect, fill=_hex_color(style.get("fill"), (1, 1, 1)), cross_out=False)
                    if item.get("type") in {"edit_text", "replace_text"}:
                        replacements.append(item)
                if replacements or any(item.get("type") == "redaction" for item in page_objects):
                    page.apply_redactions()

                for item in page_objects:
                    item_type = str(item.get("type", ""))
                    if item_type == "redaction":
                        continue
                    self._apply_object(page, item)
                self._report(progress_callback, 25 + int(45 * (page_index + 1) / max(1, result_document.page_count)))

            self._apply_document_operations(result_document, manifest.get("document_operations") or {})
            export_options = manifest.get("export_options") or {}
            if export_options.get("flatten_annotations") or export_options.get("flatten_forms"):
                result_document.bake(
                    annots=bool(export_options.get("flatten_annotations")),
                    widgets=bool(export_options.get("flatten_forms")),
                )
            token.raise_if_cancelled()
            result_document.save(
                str(temporary_path),
                # PyMuPDF's content-stream cleaner can discard the visual
                # appearance of content inserted after a redaction. Garbage
                # collection and deflate are applied only when compression is
                # selected in the export dialog.
                **self._export_save_options(export_options),
            )
            result_document.close()
            result_document = None
            self._report(progress_callback, 80)

            final_candidate = temporary_path
            signature_result: dict[str, Any] | None = None
            if signature and signature.get("enabled"):
                token.raise_if_cancelled()
                signature_result = self._sign_pdf(temporary_path, signed_path, signature)
                final_candidate = signed_path
                self._report(progress_callback, 95)

            with fitz.open(str(final_candidate)) as check:
                if check.page_count != len(page_specs):
                    raise RuntimeError("La validacion final detecto un numero de paginas inesperado.")
            os.replace(final_candidate, output_path)
            self._report(progress_callback, 100)
            return {
                "output_files": [str(output_path)],
                "page_count": len(page_specs),
                "signed": bool(signature_result),
                "signature": signature_result,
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

    def _apply_object(self, page: fitz.Page, item: dict[str, Any]) -> None:
        item_type = str(item.get("type", ""))
        style = item.get("style") or {}
        payload = item.get("payload") or {}
        rect = _page_rect(page, item)
        color = _hex_color(style.get("color"), (0, 0, 0))
        fill = _hex_color(style.get("fill"), (1, 1, 1))
        opacity = min(1.0, max(0.0, float(style.get("opacity", 1))))
        width = max(0.25, float(style.get("stroke_width", 1.5)))

        if item_type in {"text", "edit_text", "replace_text", "stamp"}:
            text = str(payload.get("text", ""))
            font_size = max(4.0, float(style.get("font_size", 14)))
            alignments = {"left": fitz.TEXT_ALIGN_LEFT, "center": fitz.TEXT_ALIGN_CENTER, "right": fitz.TEXT_ALIGN_RIGHT}
            result = page.insert_textbox(
                rect,
                text,
                fontsize=font_size,
                fontname=str(style.get("font_name", "helv")),
                fontfile=style.get("font_file"),
                color=color,
                fill_opacity=opacity,
                align=alignments.get(str(style.get("align", "left")), fitz.TEXT_ALIGN_LEFT),
                overlay=True,
            )
            if result < 0:
                raise ValueError(f"El texto del objeto {item.get('id', '')} no cabe en su cuadro.")
            return

        if item_type in {"image", "signature_visual"}:
            image_path = self._required_asset(payload.get("path"), "la imagen")
            page.insert_image(rect, filename=str(image_path), keep_proportion=bool(payload.get("keep_proportion", True)), overlay=True)
            return

        if item_type in {"highlight", "underline", "strikeout"}:
            annotation = {
                "highlight": page.add_highlight_annot,
                "underline": page.add_underline_annot,
                "strikeout": page.add_strikeout_annot,
            }[item_type](rect)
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
                if page.rotation:
                    points = [point * page.derotation_matrix for point in points]
                shape = page.new_shape()
                shape.draw_polyline(points)
                shape.finish(color=color, width=width, stroke_opacity=opacity)
                shape.commit(overlay=True)
            return

        if item_type == "shape":
            shape_kind = str(payload.get("shape", "rectangle"))
            shape = page.new_shape()
            if shape_kind == "ellipse":
                shape.draw_oval(rect)
            elif shape_kind in {"line", "arrow"}:
                shape.draw_line(rect.tl, rect.br)
            else:
                shape.draw_rect(rect)
            shape.finish(
                color=color,
                fill=fill if bool(style.get("filled", False)) else None,
                width=width,
                stroke_opacity=opacity,
                fill_opacity=opacity,
            )
            shape.commit(overlay=True)
            if shape_kind == "arrow":
                annotation = page.add_line_annot(rect.tl, rect.br)
                annotation.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
                annotation.set_colors(stroke=color)
                annotation.update(opacity=opacity)
            return

        if item_type == "form_field":
            self._upsert_form_field(page, rect, payload)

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
    def _restore_table_of_contents(source: fitz.Document, target: fitz.Document, mapping: dict[int, int]) -> None:
        mapped: list[list[Any]] = []
        for level, title, source_page in source.get_toc(simple=True):
            source_index = int(source_page) - 1
            if source_index in mapping:
                mapped.append([level, title, mapping[source_index] + 1])
        if mapped:
            target.set_toc(mapped)

    @staticmethod
    def _apply_document_operations(document: fitz.Document, operations: dict[str, Any]) -> None:
        metadata = operations.get("metadata")
        if isinstance(metadata, dict):
            current = dict(document.metadata or {})
            current.update({key: str(value) for key, value in metadata.items() if key in current})
            document.set_metadata(current)

        watermark = str(operations.get("watermark", "")).strip()
        header = str(operations.get("header", "")).strip()
        footer = str(operations.get("footer", "")).strip()
        page_numbers = bool(operations.get("page_numbers"))
        for index, page in enumerate(document):
            page_width = page.cropbox.width
            page_height = page.cropbox.height
            if watermark:
                page.insert_textbox(
                    fitz.Rect(36, page_height / 2 - 42, page_width - 36, page_height / 2 + 42),
                    watermark,
                    fontsize=42,
                    color=(0.65, 0.65, 0.65),
                    fill_opacity=0.22,
                    align=fitz.TEXT_ALIGN_CENTER,
                    overlay=True,
                )
            if header:
                page.insert_textbox(fitz.Rect(36, 18, page_width - 36, 44), header, fontsize=9, align=fitz.TEXT_ALIGN_CENTER)
            footer_text = footer
            if page_numbers:
                number = f"{index + 1} / {document.page_count}"
                footer_text = f"{footer_text}  {number}".strip()
            if footer_text:
                page.insert_textbox(
                    fitz.Rect(36, page_height - 36, page_width - 36, page_height - 14),
                    footer_text,
                    fontsize=9,
                    align=fitz.TEXT_ALIGN_CENTER,
                )

    @staticmethod
    def _can_sign_incrementally(document: fitz.Document, input_path: Path, manifest: dict[str, Any]) -> bool:
        """Return true when signing is the only operation that changes the PDF."""
        pages = list(manifest.get("pages") or [])
        if pages and len(pages) != document.page_count:
            return False
        for index, page_spec in enumerate(pages):
            if str(page_spec.get("kind", "source")) != "source":
                return False
            source_path = Path(str(page_spec.get("source_path") or input_path)).resolve()
            if source_path != input_path.resolve() or int(page_spec.get("source_index", -1)) != index:
                return False
            if int(page_spec.get("rotation", document[index].rotation)) % 360 != document[index].rotation:
                return False
            if page_spec.get("crop"):
                return False

        widgets: dict[str, fitz.Widget] = {}
        for page in document:
            widgets.update({widget.field_name or "": widget for widget in (page.widgets() or [])})
        for item in manifest.get("objects") or []:
            payload = item.get("payload") or {}
            if item.get("type") != "form_field" or not payload.get("existing"):
                return False
            widget = widgets.get(str(payload.get("name", "")))
            if widget is None or str(widget.field_value or "") != str(payload.get("value", "") or ""):
                return False
            if _rect(item) != widget.rect:
                return False
            if bool(widget.field_flags & fitz.PDF_FIELD_IS_REQUIRED) != bool(payload.get("required")):
                return False
            if bool(widget.field_flags & fitz.PDF_FIELD_IS_READ_ONLY) != bool(payload.get("read_only")):
                return False
            if str(widget.field_label or "") != str(payload.get("help", "") or ""):
                return False

        operations = manifest.get("document_operations") or {}
        if any(operations.get(key) for key in ("watermark", "header", "footer", "page_numbers")):
            return False
        requested_metadata = operations.get("metadata")
        if isinstance(requested_metadata, dict):
            current_metadata = document.metadata or {}
            if any(str(current_metadata.get(key, "")) != str(value or "") for key, value in requested_metadata.items()):
                return False
        options = manifest.get("export_options") or {}
        return not options.get("flatten_forms") and not options.get("flatten_annotations")

    @staticmethod
    def _sign_pdf(input_path: Path, output_path: Path, signature: dict[str, Any]) -> dict[str, Any]:
        try:
            from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
            from pyhanko.sign import fields, signers, timestamps
            from pyhanko.sign.fields import SigSeedSubFilter
            from pyhanko.stamp import TextStampStyle
        except ImportError as exc:  # pragma: no cover - dependency check
            raise RuntimeError("La firma digital requiere pyHanko, incluido en la instalacion completa.") from exc

        certificate_path = PDFEditorProcessor._required_asset(signature.get("certificate_path"), "el certificado P12/PFX")
        passphrase = str(signature.get("password", "")).encode("utf-8")
        signer = signers.SimpleSigner.load_pkcs12(str(certificate_path), passphrase=passphrase)
        if signer is None:
            raise ValueError("No se pudo abrir el certificado. Comprueba el archivo y la contrasena.")

        field_name = str(signature.get("field_name") or "EverendSignature")
        metadata = signers.PdfSignatureMetadata(
            field_name=field_name,
            reason=str(signature.get("reason", "")) or None,
            location=str(signature.get("location", "")) or None,
            subfilter=SigSeedSubFilter.PADES,
        )
        timestamper = None
        tsa_url = str(signature.get("tsa_url", "")).strip()
        if tsa_url:
            timestamper = timestamps.HTTPTimeStamper(tsa_url)

        with input_path.open("rb") as source:
            writer = IncrementalPdfFileWriter(source)
            if signature.get("visible", True):
                box = signature.get("box") or {"x": 36, "y": 36, "width": 180, "height": 54}
                page_index = max(0, int(signature.get("page_index", 0)))
                page_count = len(writer.root["/Pages"]["/Kids"])
                page_index = min(page_index, max(0, page_count - 1))
                rect = _rect(box)
                with fitz.open(str(input_path)) as layout_document:
                    page_height = layout_document[page_index].cropbox.height
                fields.append_signature_field(
                    writer,
                    fields.SigFieldSpec(
                        sig_field_name=field_name,
                        on_page=page_index,
                        box=(rect.x0, page_height - rect.y1, rect.x1, page_height - rect.y0),
                    ),
                )
            stamp_style = TextStampStyle(
                stamp_text="Firmado digitalmente por %(signer)s\n%(ts)s",
                border_width=1,
            )
            pdf_signer = signers.PdfSigner(metadata, signer=signer, timestamper=timestamper, stamp_style=stamp_style)
            with output_path.open("wb") as target:
                pdf_signer.sign_pdf(writer, output=target)

        validation = "cryptographically-valid"
        trusted = False
        try:
            from pyhanko.pdf_utils.reader import PdfFileReader
            from pyhanko.sign.validation import validate_pdf_signature

            with output_path.open("rb") as signed_file:
                reader = PdfFileReader(signed_file)
                if not reader.embedded_signatures:
                    raise RuntimeError("El PDF final no contiene la firma esperada.")
                status = validate_pdf_signature(reader.embedded_signatures[-1])
                if not status.intact or not status.valid:
                    raise RuntimeError("La comprobacion criptografica de la firma no fue valida.")
                trusted = bool(status.trusted)
        except Exception as exc:
            output_path.unlink(missing_ok=True)
            raise RuntimeError(f"No se pudo validar la firma generada: {exc}") from exc
        return {
            "field_name": field_name,
            "profile": "PAdES-B-B",
            "timestamped": bool(tsa_url),
            "validation": validation,
            "trusted": trusted,
        }

    @staticmethod
    def _report(callback: ProgressCallback | None, value: int) -> None:
        if callback:
            callback(value)
