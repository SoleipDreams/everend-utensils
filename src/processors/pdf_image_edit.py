"""In-place editing of the images of a PDF page.

Every image is identified by its position in the drawing order, not by its box. An edit rewrites only
the instruction that draws that image, inside a private copy of the content stream, so the layer order,
the stored pixels, the colour space and everything around it stay as they were.

Coordinates given and received here are those of the editor: points from the top left corner of the
visible page, before applying the rotation of the page. Internally, "display" matrices map the unit
square of an image, with its first pixel at (0, 0) and growing downwards, to those coordinates.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import struct
import zlib
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Iterator

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from .pdf_text_fonts import page_number


ACTIONS = ("move", "resize", "rotate", "flip", "opacity", "crop", "replace", "delete")
_PLACEMENT_ACTIONS = ("move", "resize", "rotate", "flip")
_SIDES = ("left", "top", "right", "bottom")
_FITS = ("fit", "fill", "stretch")
_MAX_DEPTH = 12

_UNIT_FLIP = fitz.Matrix(1, 0, 0, -1, 0, 1)
_MIRROR = fitz.Matrix(-1, 0, 0, 1, 1, 0)
_QUARTER_TURN = fitz.Matrix(0, 1, -1, 0, 1, 0)
# EXIF orientation -> where each stored pixel goes, within the unit square, for the photo to be upright.
_ORIENTATIONS = {
    2: fitz.Matrix(-1, 0, 0, 1, 1, 0), 3: fitz.Matrix(-1, 0, 0, -1, 1, 1), 4: fitz.Matrix(1, 0, 0, -1, 0, 1),
    5: fitz.Matrix(0, 1, 1, 0, 0, 0), 6: fitz.Matrix(0, 1, -1, 0, 1, 0), 7: fitz.Matrix(0, -1, -1, 0, 1, 1),
    8: fitz.Matrix(0, -1, 1, 0, 0, 1),
}


# ---------------------------------------------------------------- content streams

_TOKEN = re.compile(
    rb"[\x00\t\n\f\r ]+|%[^\r\n]*"
    rb"|(?P<word>[^\x00\t\n\f\r ()<>\[\]{}/%]+)"
    rb"|(?P<name>/[^\x00\t\n\f\r ()<>\[\]{}/%]*)"
    rb"|(?P<string>\()"
    rb"|(?P<open><<|\[)|(?P<close>>>|\])"
    rb"|(?P<hex><[^>]*>?)"
    rb"|[{}>)]"
)
_PLAIN_STRING = re.compile(rb"\([^()\\]*+(?:\\.[^()\\]*+)*+\)", re.DOTALL)
_INLINE_END = re.compile(rb"(?:(?<=[\x00\t\n\f\r >])|^)EI(?=[\x00\t\n\f\r /<\[(]|$)")
_INLINE_KEYS = {"BPC": "BitsPerComponent", "CS": "ColorSpace", "D": "Decode", "DP": "DecodeParms", "F": "Filter", "H": "Height", "IM": "ImageMask", "I": "Interpolate", "W": "Width", "L": "Length"}
_INLINE_NAMES = {"G": "DeviceGray", "RGB": "DeviceRGB", "CMYK": "DeviceCMYK", "I": "Indexed", "AHx": "ASCIIHexDecode", "A85": "ASCII85Decode", "LZW": "LZWDecode", "Fl": "FlateDecode", "RL": "RunLengthDecode", "CCF": "CCITTFaxDecode", "DCT": "DCTDecode"}


@dataclass(slots=True)
class _Op:
    name: bytes
    args: list[Any]
    start: int
    end: int
    data: tuple[bytes, bytes] | None = None  # Dictionary and samples of an inline image.


def _string_end(content: bytes, start: int) -> int:
    match = _PLAIN_STRING.match(content, start)
    if match:
        return match.end()
    depth, position = 0, start
    while position < len(content):
        byte = content[position]
        if byte == 0x5C:
            position += 1
        elif byte == 0x28:
            depth += 1
        elif byte == 0x29:
            depth -= 1
            if not depth:
                return position + 1
        position += 1
    return len(content)


def _inline_samples_end(content: bytes, start: int, header: bytes) -> tuple[int, int]:
    """End of the samples of an inline image and end of its EI operator."""
    fields = _inline_fields(header)
    if "Filter" not in fields:
        components = {"DeviceGray": 1, "DeviceRGB": 3, "DeviceCMYK": 4}.get(fields.get("ColorSpace", "/DeviceGray").strip("/[ "), 0)
        if fields.get("ColorSpace", "").startswith("[/Indexed"):
            components = 1
        try:
            bits = 1 if fields.get("ImageMask") == "true" else int(fields.get("BitsPerComponent", 8))
            size = (int(fields["Width"]) * components * bits + 7) // 8 * int(fields["Height"])
        except (KeyError, ValueError):
            size = 0
        closing = re.compile(rb"[\x00\t\n\f\r ]*EI(?![^\x00\t\n\f\r /<\[(])").match(content, start + size) if size else None
        if closing:
            return start + size, closing.end()
    position = start
    while match := _INLINE_END.search(content, position):
        # The same two letters may appear inside the samples, where what follows is not text.
        if all(byte in b"\t\n\f\r\x00" or 32 <= byte < 127 for byte in content[match.end():match.end() + 12]):
            return match.start(), match.end()
        position = match.end()
    return len(content), len(content)


def _operations(content: bytes) -> list[_Op]:
    """Split a content stream into its instructions, with the position of each one."""
    result: list[_Op] = []
    args: list[Any] = []
    begin: int | None = None
    depth = position = 0
    inline = -1
    while position < len(content):
        match = _TOKEN.match(content, position)
        if match is None:
            position += 1
            continue
        kind, start, position = match.lastgroup, match.start(), match.end()
        if kind is None:
            continue
        if kind == "string":
            position = _string_end(content, start)
        if begin is None:
            begin = start
        if kind == "open":
            depth += 1
        elif kind == "close":
            depth = max(0, depth - 1)
            if not depth:
                args.append(None)
        elif depth:
            continue
        elif kind == "name":
            args.append(match.group())
        elif kind != "word":
            args.append(None)
        else:
            word = match.group()
            if word[0] in b"+-.0123456789":
                args.append(word)
                continue
            if word == b"BI":
                inline, args = position, []
                continue
            if word == b"ID" and inline >= 0:
                header = content[inline:start]
                samples, position = _inline_samples_end(content, position + 1, header)
                result.append(_Op(b"BI", [], begin, position, (header, content[match.end() + 1:samples])))
                inline = -1
            elif word in (b"true", b"false", b"null"):
                args.append(None)
                continue
            else:
                result.append(_Op(word, args, begin, position))
            args, begin = [], None
    return result


def _inline_fields(header: bytes) -> dict[str, str]:
    """Dictionary of an inline image, written with the full names a regular image object uses."""
    tokens: list[tuple[str, bytes]] = []
    position = 0
    while match := _TOKEN.match(header, position):
        position = _string_end(header, match.start()) if match.lastgroup == "string" else match.end()
        if match.lastgroup:
            tokens.append((match.lastgroup, header[match.start():position]))
    fields: dict[str, str] = {}
    index = 0
    while index < len(tokens) - 1:
        key = tokens[index][1].decode("latin1").lstrip("/")
        key = _INLINE_KEYS.get(key, key)
        index += 1
        depth, parts = 0, []
        while index < len(tokens):
            kind, raw = tokens[index]
            text = raw.decode("latin1")
            if kind == "name" and (key in {"ColorSpace", "Filter"}):
                text = "/" + _INLINE_NAMES.get(text[1:], text[1:])
            depth += (kind == "open") - (kind == "close")
            parts.append(text)
            index += 1
            if depth <= 0:
                break
        fields[key] = " ".join(parts).replace("[ ", "[").replace(" ]", "]")
    return fields


def _numbers(args: list[Any], count: int) -> list[float] | None:
    if len(args) < count:
        return None
    values = []
    for value in args[-count:]:
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            return None
    return values


def _name(raw: bytes) -> str:
    return re.sub(rb"#([0-9a-fA-F]{2})", lambda found: bytes([int(found[1], 16)]), raw[1:]).decode("latin1")


def _cm(matrix: fitz.Matrix) -> bytes:
    if _is_identity(matrix):
        return b""
    return (" ".join(f"{value:.9f}".rstrip("0").rstrip(".") or "0" for value in matrix) + " cm ").encode()


def _is_identity(matrix: fitz.Matrix, tolerance: float = 1e-7) -> bool:
    return all(abs(value - expected) <= tolerance for value, expected in zip(matrix, (1, 0, 0, 1, 0, 0)))


def _inverse(matrix: fitz.Matrix) -> fitz.Matrix:
    """Full precision inverse. The one of PyMuPDF works with 32-bit numbers."""
    a, b, c, d, e, f = matrix
    determinant = a * d - b * c
    return fitz.Matrix(d / determinant, -b / determinant, -c / determinant, a / determinant,
                       (c * f - d * e) / determinant, (b * e - a * f) / determinant)


def _multiply(*matrices: Any) -> fitz.Matrix:
    a, b, c, d, e, f = matrices[0]
    for other in matrices[1:]:
        g, h, i, j, k, m = other
        a, b, c, d, e, f = a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m
    return fitz.Matrix(a, b, c, d, e, f)


def _points(matrix: Any, rect: tuple[float, float, float, float] = (0, 0, 1, 1)) -> list[tuple[float, float]]:
    a, b, c, d, e, f = matrix
    x0, y0, x1, y1 = rect
    return [(a * x + c * y + e, b * x + d * y + f) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def _box(points: Iterable[tuple[float, float]]) -> fitz.Rect:
    xs, ys = zip(*points)
    return fitz.Rect(min(xs), min(ys), max(xs), max(ys))


def _overlap(left: fitz.Rect | None, right: fitz.Rect | None) -> fitz.Rect:
    """Intersection that also works for empty rectangles, unlike the operator of PyMuPDF."""
    if left is None or right is None:
        return fitz.Rect(left or right)
    x0, y0 = max(left.x0, right.x0), max(left.y0, right.y0)
    return fitz.Rect(x0, y0, max(x0, min(left.x1, right.x1)), max(y0, min(left.y1, right.y1)))


def _inside(inner: fitz.Rect, outer: fitz.Rect, tolerance: float = 0.01) -> bool:
    return (inner.x0 >= outer.x0 - tolerance and inner.y0 >= outer.y0 - tolerance
            and inner.x1 <= outer.x1 + tolerance and inner.y1 <= outer.y1 + tolerance)


# ---------------------------------------------------------------- inventory

@dataclass(slots=True)
class _State:
    ctm: fitz.Matrix
    clip: fitz.Rect | None = None  # In page space.
    plain_clip: bool = True        # The clip is exactly that rectangle.
    text_clip: bool = False
    alpha: float = 1.0
    mask: bool = False
    text_mode: int = 0


@dataclass(eq=False)
class _Stream:
    """One use of a content stream: the page, or a form each time it is drawn."""

    content: bytes
    operations: list[_Op]
    owner: int      # Object that holds the resources, and where inside it.
    resources: str
    base: fitz.Matrix
    xref: int = 0
    parent: ImageDraw | None = None
    matrix: fitz.Matrix = field(default_factory=lambda: fitz.Matrix(1, 1))
    bbox: fitz.Rect | None = None
    stray: list[_Op] = field(default_factory=list)  # Q operators without their q.
    open_levels: int = 1
    ambiguous: bool = False  # Viewers disagree about the state after one of those Q operators.


@dataclass(eq=False)
class ImageDraw:
    """An instruction that draws an image, or a form that contains images."""

    stream: _Stream
    op: _Op
    name: str
    xref: int
    state: _State
    levels: list[list[tuple[str, bytes]]]
    outer_alpha: float
    outer_mask: bool
    in_text: bool
    hidden: bool
    index: int = -1
    matrix: fitz.Matrix = field(default_factory=lambda: fitz.Matrix(1, 1))
    full: fitz.Rect = field(default_factory=fitz.Rect)
    bounds: fitz.Rect = field(default_factory=fitz.Rect)
    size: tuple[int, int] = (0, 0)
    stencil: bool = False

    @property
    def id(self) -> str:
        return f"image-d{self.index}"

    @property
    def container(self) -> int:
        return self.stream.xref

    @property
    def opacity(self) -> float:
        return self.outer_alpha * self.state.alpha

    @property
    def visible(self) -> bool:
        return not self.hidden and self.bounds.width > 0 and self.bounds.height > 0

    @property
    def tilted(self) -> bool:
        return not _straight(self.matrix)

    def _streams(self) -> Iterator[_Stream]:
        stream: _Stream | None = self.stream
        while stream is not None:
            yield stream
            stream = stream.parent.stream if stream.parent else None

    def blocked(self) -> dict[str, dict[str, str]]:
        """Actions that cannot be done on this image, with the reason."""
        a, b, c, d = tuple(self.matrix)[:4]
        if abs(a * d - b * c) < 1e-9:
            reason, actions = ("image_flat", "La imagen no tiene superficie visible y solo se puede eliminar."), ACTIONS[:-1]
        elif self.in_text:
            reason, actions = ("image_in_text", "El PDF dibuja esta imagen dentro de un bloque de texto y solo se puede eliminar."), ACTIONS[:-1]
        elif self.state.text_clip:
            reason, actions = ("clipped_by_text", "La imagen está recortada con la forma de unas letras y no se puede mover."), _PLACEMENT_ACTIONS
        elif (self.state.clip is not None or self.state.mask) and any(stream.ambiguous for stream in self._streams()):
            reason, actions = ("page_code_damaged", "El código de la página está mal cerrado y mover la imagen podría alterar lo que la rodea."), _PLACEMENT_ACTIONS
        elif self.outer_mask:
            reason, actions = ("container_mask", "La imagen pertenece a un grupo con una máscara fija y no se puede mover."), _PLACEMENT_ACTIONS
        else:
            return {}
        return {action: {"code": reason[0], "message": reason[1]} for action in actions}


def _negligible(small: float, large: float) -> bool:
    return abs(small) <= 1e-3 * abs(large)


def display_matrix(page: fitz.Page) -> fitz.Matrix:
    """PDF space to editor coordinates. PyMuPDF ignores the crop of turned pages here."""
    if page.rotation == 0:
        return page.transformation_matrix
    kind, value = page.parent.xref_get_key(page.xref, "UserUnit")
    unit = float(value) if kind in {"int", "float", "real"} else 1.0
    crop = page.cropbox
    return fitz.Matrix(unit, 0, 0, -unit, -unit * crop.x0, unit * (page.mediabox.y1 - crop.y0))


class _Document:
    """Cached access to the objects that the content streams refer to."""

    def __init__(self, document: fitz.Document):
        self.document = document
        self._keys: dict[tuple[int, str], tuple[str, str]] = {}
        self._forms: dict[int, tuple[bytes, list[_Op]]] = {}
        self._with_images: dict[int, bool] = {}
        self._hidden_layers = {xref for xref, layer in (document.get_ocgs() or {}).items() if not layer.get("on", True)}

    def key(self, xref: int, path: str) -> tuple[str, str]:
        entry = (xref, path)
        if entry not in self._keys:
            try:
                self._keys[entry] = self.document.xref_get_key(xref, path)
            except Exception:  # noqa: BLE001 - damaged objects count as absent
                self._keys[entry] = ("null", "null")
        return self._keys[entry]

    def numbers(self, xref: int, path: str, count: int) -> list[float] | None:
        kind, value = self.key(xref, path)
        if kind == "xref":
            value = self.document.xref_object(int(value.split()[0]), compressed=True)
        return _numbers(re.findall(r"[+-]?(?:\d+\.?\d*|\.\d+)", value), count) if kind in {"array", "xref"} else None

    def integer(self, xref: int, path: str) -> int:
        kind, value = self.key(xref, path)
        if kind == "xref":
            value = self.document.xref_object(int(value.split()[0]), compressed=True)
        try:
            return int(float(value))
        except ValueError:
            return 0

    def form(self, xref: int) -> tuple[bytes, list[_Op]]:
        if xref not in self._forms:
            content = self.document.xref_stream(xref) or b""
            self._forms[xref] = (content, _operations(content))
        return self._forms[xref]

    def object_resources(self, xref: int) -> tuple[int, str] | None:
        """Location of the resources of a page, which may inherit them, or of a form."""
        for _ in range(50):
            if self.key(xref, "Resources")[0] in {"xref", "dict"}:
                return xref, "Resources"
            kind, parent = self.key(xref, "Parent")
            if kind != "xref":
                return None
            xref = int(parent.split()[0])
        return None

    def resource(self, owner: int, resources: str, category: str, name: str) -> tuple[str, str]:
        return self.key(owner, f"{resources}/{category}/{name}") if name else ("null", "null")

    def draws_images(self, xref: int, resources: tuple[int, str], depth: int = 0) -> bool:
        if xref not in self._with_images:
            self._with_images[xref] = False  # Also ends the search in a form that contains itself.
            resources = self.object_resources(xref) or resources
            for op in self.form(xref)[1]:
                if op.name == b"BI":
                    self._with_images[xref] = True
                elif op.name == b"Do" and op.args and op.args[-1]:
                    kind, value = self.resource(*resources, "XObject", _name(op.args[-1]))
                    if kind == "xref":
                        child = int(value.split()[0])
                        subtype = self.key(child, "Subtype")[1]
                        if subtype == "/Image" or subtype == "/Form" and depth < _MAX_DEPTH and self.draws_images(child, resources, depth + 1):
                            self._with_images[xref] = True
                if self._with_images[xref]:
                    break
        return self._with_images[xref]

    def layer_hidden(self, kind: str, value: str) -> bool:
        if kind != "xref" or not self._hidden_layers:
            return False
        xref = int(value.split()[0])
        if xref in self._hidden_layers:
            return True
        if self.key(xref, "Type")[1] != "/OCMD" or self.key(xref, "P")[1] not in {"null", "/AnyOn"} or self.key(xref, "VE")[0] != "null":
            return False
        members = [int(found) for found in re.findall(r"(\d+) 0 R", self.key(xref, "OCGs")[1])]
        return bool(members) and all(member in self._hidden_layers for member in members)


_PATH_OPERATORS = {b"m", b"l", b"c", b"v", b"y", b"h", b"re"}
_PAINT_OPERATORS = {b"n", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"s", b"S"}
_SHOW_TEXT = {b"Tj", b"TJ", b"'", b'"'}
_FILL_COLOR = {b"g": "fill", b"rg": "fill", b"k": "fill", b"cs": "fill", b"sc": "fill-value", b"scn": "fill-value"}
_STROKE_COLOR = {b"G": "stroke", b"RG": "stroke", b"K": "stroke", b"CS": "stroke", b"SC": "stroke-value", b"SCN": "stroke-value"}
_PARAMETERS = {name: name.decode() for name in (b"w", b"J", b"j", b"M", b"d", b"ri", b"i", b"Tc", b"Tw", b"Tz", b"TL", b"Tf", b"Tr", b"Ts")}
_STATE_OPERATORS = {**_FILL_COLOR, **_STROKE_COLOR, **_PARAMETERS, b"cm": "cm", b"gs": "gs"}


def _remember(level: list[tuple[str, bytes]], key: str, code: bytes) -> None:
    """Add a state instruction, dropping the earlier ones that it cancels out."""
    if key not in {"cm", "gs", "clip"}:
        level[:] = [entry for entry in level if entry[0] != key and not (key in {"fill", "stroke"} and entry[0] == f"{key}-value")]
    level.append((key, code))


def _walk(objects: _Document, stream: _Stream, initial: _State, outer_alpha: float, outer_mask: bool, hidden: bool, ancestors: tuple[int, ...]) -> Iterator[ImageDraw]:
    """Follow the graphics state of a stream and yield what it draws, in order, forms before their content."""
    state = initial
    saved: list[_State] = []
    levels: list[list[tuple[str, bytes]]] = [[]]
    path: list[tuple[float, float]] = []
    path_start = -1
    rectangles = 0
    clip_end = -1
    in_text = False
    layers: list[bool] = []
    content = stream.content
    for op in stream.operations:
        name = op.name
        if name in _PATH_OPERATORS:
            if path_start < 0:
                path_start = op.start
            if name == b"re":
                values = _numbers(op.args, 4)
                if values:
                    x, y, width, height = values
                    path.extend(_points(state.ctm, (x, y, x + width, y + height)))
                    rectangles += 1
            else:
                rectangles += 100
                count = {b"m": 2, b"l": 2, b"c": 6, b"v": 4, b"y": 4}.get(name, 0)
                values = _numbers(op.args, count) if count else None
                a, b, c, d, e, f = state.ctm
                for index in range(0, count if values else 0, 2):
                    x, y = values[index], values[index + 1]  # type: ignore[index]
                    path.append((a * x + c * y + e, b * x + d * y + f))
        elif name in (b"W", b"W*"):
            clip_end = op.end
        elif name in _PAINT_OPERATORS:
            if clip_end >= 0 and path_start >= 0:
                area = _box(path) if path else fitz.Rect()
                state = replace(state, clip=_overlap(state.clip, area), plain_clip=state.plain_clip and rectangles == 1 and _straight(state.ctm))
                levels[-1].append(("clip", content[path_start:clip_end] + b" n"))
            path, path_start, rectangles, clip_end = [], -1, 0, -1
        elif name == b"q":
            saved.append(state)
            levels.append([])
        elif name == b"Q":
            if saved:
                state = saved.pop()
                levels.pop()
            else:
                stream.stray.append(op)
                stream.ambiguous = stream.ambiguous or bool(levels[0])
        elif name in _STATE_OPERATORS:
            key = _STATE_OPERATORS[name]
            if name == b"cm":
                values = _numbers(op.args, 6)
                if not values:
                    continue
                state = replace(state, ctm=_multiply(values, state.ctm))
            elif name == b"gs" and op.args and op.args[-1]:
                resource = f"{stream.resources}/ExtGState/{_name(op.args[-1])}"
                kind, value = objects.key(stream.owner, f"{resource}/ca")
                if kind in {"int", "float", "real"}:
                    state = replace(state, alpha=min(1.0, max(0.0, float(value))))
                kind, value = objects.key(stream.owner, f"{resource}/SMask")
                if kind != "null":
                    state = replace(state, mask=value != "/None")
            elif name == b"Tr":
                values = _numbers(op.args, 1)
                state = replace(state, text_mode=int(values[0]) if values else 0)
            _remember(levels[-1], key, content[op.start:op.end])
        elif name == b"BT":
            in_text = True
        elif name == b"ET":
            in_text = False
        elif name in _SHOW_TEXT:
            if state.text_mode >= 4:
                state = replace(state, text_clip=True)
        elif name in (b"BDC", b"BMC"):
            off = False
            if name == b"BDC" and len(op.args) >= 2 and op.args[-2] == b"/OC" and op.args[-1]:
                off = objects.layer_hidden(*objects.resource(stream.owner, stream.resources, "Properties", _name(op.args[-1])))
            layers.append(off)
        elif name == b"EMC":
            if layers:
                layers.pop()
        elif name == b"BI" or name == b"Do" and op.args and op.args[-1]:
            xref, resource, is_form = 0, "", False
            if name == b"Do":
                resource = _name(op.args[-1])
                kind, value = objects.resource(stream.owner, stream.resources, "XObject", resource)
                if kind != "xref":
                    continue
                xref = int(value.split()[0])
                subtype = objects.key(xref, "Subtype")[1]
                is_form = subtype == "/Form"
                if not is_form and subtype != "/Image":
                    continue
            if is_form and (xref in ancestors or len(ancestors) >= _MAX_DEPTH or not objects.draws_images(xref, (stream.owner, stream.resources))):
                continue
            off = hidden or any(layers) or bool(xref) and objects.layer_hidden(*objects.key(xref, "OC"))
            draw = ImageDraw(stream, op, resource, xref, state, [list(level) for level in levels], outer_alpha, outer_mask, in_text, off)
            yield draw
            if not is_form:
                continue
            matrix = fitz.Matrix(*(objects.numbers(xref, "Matrix", 6) or (1, 0, 0, 1, 0, 0)))
            box = objects.numbers(xref, "BBox", 4)
            bbox = fitz.Rect(min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])) if box else None
            base = _multiply(matrix, state.ctm)
            owner, resources = objects.object_resources(xref) or (stream.owner, stream.resources)
            code, operations = objects.form(xref)
            child = _Stream(code, operations, owner, resources, base, xref, draw, matrix, bbox)
            group = objects.key(xref, "Group")[0] in {"dict", "xref"}
            inner = _State(
                base, _overlap(state.clip, _box(_points(base, tuple(bbox)))) if bbox else state.clip,
                state.plain_clip and (bbox is None or _straight(base)), state.text_clip, 1.0 if group else state.alpha,
            )
            yield from _walk(objects, child, inner, outer_alpha * (state.alpha if group else 1.0), outer_mask or state.mask, off, (*ancestors, xref))
    stream.open_levels = len(levels)


def _straight(matrix: fitz.Matrix) -> bool:
    a, b, c, d = tuple(matrix)[:4]
    return _negligible(b, a) and _negligible(c, d) or _negligible(a, b) and _negligible(d, c)


def list_images(page: fitz.Page, objects: _Document | None = None) -> list[ImageDraw]:
    """Every image that the page draws, from back to front, including the ones that are not visible."""
    content = page.read_contents()
    if not page.get_images(full=True) and b"BI" not in content:
        return []
    objects = objects or _Document(page.parent)
    owner, resources = objects.object_resources(page.xref) or (page.xref, "Resources")
    to_display = display_matrix(page)
    stream = _Stream(content, _operations(content), owner, resources, fitz.Matrix(1, 1))
    crop = page.cropbox
    scale = to_display.a
    visible_page = fitz.Rect(0, 0, crop.width * scale, crop.height * scale)
    result = []
    for draw in _walk(objects, stream, _State(fitz.Matrix(1, 1)), 1.0, False, False, ()):
        if draw.xref and objects.key(draw.xref, "Subtype")[1] == "/Form":
            continue
        draw.index = len(result)
        draw.matrix = _multiply(_UNIT_FLIP, draw.state.ctm, to_display)
        draw.full = _box(_points(draw.matrix))
        clip = _box(_points(to_display, tuple(draw.state.clip))) if draw.state.clip is not None else None
        draw.bounds = _overlap(_overlap(draw.full, clip), visible_page)
        if draw.xref:
            draw.size = (objects.integer(draw.xref, "Width"), objects.integer(draw.xref, "Height"))
            draw.stencil = objects.key(draw.xref, "ImageMask")[1] == "true"
        else:
            fields = _inline_fields(draw.op.data[0]) if draw.op.data else {}
            draw.size = tuple(int(fields.get(key, "0")) if fields.get(key, "0").isdigit() else 0 for key in ("Width", "Height"))  # type: ignore[assignment]
            draw.stencil = fields.get("ImageMask") == "true"
        result.append(draw)
    return result


class ImageInspector:
    """Describes the images of a document for the editor."""

    def __init__(self, document: fitz.Document):
        self._objects = _Document(document)
        self._digests: dict[int, str] = {}
        self._found: list[tuple[dict[str, Any], str]] = []

    def identity(self, draw: ImageDraw) -> str:
        """Same value for the same picture, even if the file stores it more than once."""
        if not draw.xref:
            return hashlib.blake2b(b"\0".join(draw.op.data or ())).hexdigest()
        if draw.xref not in self._digests:
            document = self._objects.document
            digest = hashlib.blake2b(repr([self._objects.key(draw.xref, key) for key in ("Width", "Height", "BitsPerComponent", "Decode", "ImageMask")]).encode())
            digest.update(document.xref_stream_raw(draw.xref) or b"")
            kind, mask = self._objects.key(draw.xref, "SMask")
            if kind == "xref":
                digest.update(document.xref_stream_raw(int(mask.split()[0])) or b"")
            self._digests[draw.xref] = digest.hexdigest()
        return self._digests[draw.xref]

    def describe(self, page: fitz.Page) -> list[dict[str, Any]]:
        blocks = []
        for draw in list_images(page, self._objects):
            if not draw.visible:
                continue
            blocked = draw.blocked()
            clip = None
            if draw.state.clip is not None:
                area = _box(_points(display_matrix(page), tuple(draw.state.clip)))
                clip = None if _inside(draw.full, area) and draw.state.plain_clip else {**_bounds(area), "rectangular": draw.state.plain_clip}
            block = {
                "id": draw.id,
                "bounds": _bounds(draw.bounds),
                "draw_index": draw.index,
                "xref": draw.xref,
                "matrix": [round(value, 6) for value in draw.matrix],
                "quad": [[round(x, 4), round(y, 4)] for x, y in _points(draw.matrix)],
                "clip": clip,
                "opacity": round(draw.opacity, 4),
                "container": draw.container or None,
                "pixel_width": draw.size[0],
                "pixel_height": draw.size[1],
                "inline": not draw.xref,
                "stencil": draw.stencil,
                "tilted": draw.tilted,
                "actions": [action for action in ACTIONS if action not in blocked],
                "blocked_actions": blocked,
                "occurrences": 1,
            }
            blocks.append(block)
            self._found.append((block, self.identity(draw)))
        return blocks

    def count_occurrences(self) -> None:
        totals = Counter(identity for _, identity in self._found)
        for block, identity in self._found:
            block["occurrences"] = totals[identity]


def _bounds(rect: fitz.Rect) -> dict[str, float]:
    return {"x": rect.x0, "y": rect.y0, "width": rect.x1 - rect.x0, "height": rect.y1 - rect.y0}


# ---------------------------------------------------------------- pixels

@dataclass(frozen=True)
class _Asset:
    """An image object of the target document and how to turn its pixels upright."""

    xref: int
    width: int   # Already upright.
    height: int
    orientation: fitz.Matrix


def _new_object(document: fitz.Document, source: str, data: bytes, stream_filter: str | None = None, parameters: str = "null") -> int:
    xref = document.get_new_xref()
    document.update_object(xref, source)
    if stream_filter is None:
        for key in ("Filter", "DecodeParms"):
            document.xref_set_key(xref, key, "null")
        document.update_stream(xref, data)
    else:
        document.update_stream(xref, data, compress=0)
        # Storing the data clears both keys.
        document.xref_set_key(xref, "Filter", f"/{stream_filter}")
        document.xref_set_key(xref, "DecodeParms", parameters)
    return xref


def _add_picture(document: fitz.Document, image: Any, profile: bytes | None = None, mask: int = 0) -> int:
    """Store a decoded picture without loss, reusing the PNG encoder because its data is valid in a PDF."""
    extra = f"/SMask {mask} 0 R" if mask else ""
    if image.mode == "CMYK":
        space = _color_space(document, "CMYK", profile)
        return _new_object(document, f"<</Type/XObject/Subtype/Image/Width {image.width}/Height {image.height}/ColorSpace {space}/BitsPerComponent 8{extra}>>", image.tobytes())
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    raw = buffer.getvalue()
    chunks: dict[bytes, bytes] = {}
    position = 8
    while position < len(raw):
        length, kind = struct.unpack_from(">I4s", raw, position)
        chunks[kind] = chunks.get(kind, b"") + raw[position + 8:position + 8 + length]
        position += length + 12
    width, height, bits, color = struct.unpack_from(">IIBB", chunks[b"IHDR"])
    if color == 3:
        palette = chunks[b"PLTE"]
        space = f"[/Indexed/DeviceRGB {len(palette) // 3 - 1}<{palette.hex()}>]"
    else:
        space = _color_space(document, "RGB" if color == 2 else "L", profile)
    parameters = f"<</Predictor 15/Colors {3 if color == 2 else 1}/BitsPerComponent {bits}/Columns {width}>>"
    return _new_object(document, f"<</Type/XObject/Subtype/Image/Width {width}/Height {height}/ColorSpace {space}/BitsPerComponent {bits}{extra}>>", chunks[b"IDAT"], "FlateDecode", parameters)


def _color_space(document: fitz.Document, mode: str, profile: bytes | None) -> str:
    device, components, signature = {"L": ("/DeviceGray", 1, b"GRAY"), "RGB": ("/DeviceRGB", 3, b"RGB "), "CMYK": ("/DeviceCMYK", 4, b"CMYK")}[mode]
    if not profile or profile[16:20] != signature:
        return device
    return f"[/ICCBased {_new_object(document, f'<</N {components}/Alternate {device}>>', profile)} 0 R]"


def _load_asset(document: fitz.Document, path: Path) -> _Asset:
    """Add an image file to the document. JPEG files are stored as they are."""
    from PIL import Image, ImageOps

    try:
        raw = path.read_bytes()
        with Image.open(io.BytesIO(raw)) as source:
            profile = source.info.get("icc_profile")
            if source.format in {"JPEG", "MPO"} and source.mode in {"L", "RGB", "CMYK"}:
                source.load()
                space = _color_space(document, source.mode, profile)
                # Adobe programs store CMYK photos with the ink values inverted.
                inverted = "/Decode[1 0 1 0 1 0 1 0]" if source.mode == "CMYK" and "adobe" in source.info else ""
                xref = _new_object(document, f"<</Type/XObject/Subtype/Image/Width {source.width}/Height {source.height}/ColorSpace {space}/BitsPerComponent 8{inverted}>>", raw, "DCTDecode")
                turn = source.getexif().get(0x112, 1)
                size = (source.height, source.width) if turn in {5, 6, 7, 8} else source.size
                return _Asset(xref, *size, _ORIENTATIONS.get(turn, fitz.Matrix(1, 1)))
            source.load()
            image = ImageOps.exif_transpose(source)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"No se pudo leer la imagen {path.name}: {exc}") from exc
    mask = 0
    if "transparency" in image.info or image.mode in {"RGBA", "LA", "PA", "RGBa", "La"}:
        image = image.convert("RGBA")
        alpha = image.getchannel("A")
        if alpha.getextrema() != (255, 255):
            mask = _add_picture(document, alpha)
        image = image.convert("RGB")
    elif image.mode not in {"1", "L", "P", "RGB", "CMYK", "I", "I;16"}:
        image = image.convert("RGB")
    if image.mode == "RGB" and raw[8:12] == b"WEBP" and b"VP8 " in raw[12:200]:
        # The file already lost detail when it was compressed, so lossless storage would only add size.
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=95, subsampling=2)
        space = _color_space(document, "RGB", profile)
        extra = f"/SMask {mask} 0 R" if mask else ""
        xref = _new_object(document, f"<</Type/XObject/Subtype/Image/Width {image.width}/Height {image.height}/ColorSpace {space}/BitsPerComponent 8{extra}>>", buffer.getvalue(), "DCTDecode")
    else:
        xref = _add_picture(document, image, profile, mask)
    return _Asset(xref, image.width, image.height, fitz.Matrix(1, 1))


def _crop_rows(data: bytes, stride: int, bits: int, box: tuple[int, int, int, int]) -> bytes:
    """Cut out samples of any depth without decoding them. ``bits`` is the size of a pixel."""
    x0, y0, x1, y1 = box
    if not x0 * bits % 8 and not (x1 - x0) * bits % 8:
        first, last = x0 * bits // 8, x1 * bits // 8
        return b"".join(data[row * stride + first:row * stride + last] for row in range(y0, y1))
    width = (x1 - x0) * bits
    size = (width + 7) // 8
    mask = (1 << width) - 1
    drop = stride * 8 - x1 * bits
    return b"".join(
        (((int.from_bytes(data[row * stride:(row + 1) * stride], "big") >> drop) & mask) << (size * 8 - width)).to_bytes(size, "big")
        for row in range(y0, y1)
    )


def _crop_image(document: fitz.Document, xref: int, box: tuple[float, float, float, float]) -> tuple[int, tuple[float, float, float, float]]:
    """New image object with only the given part, as fractions of the stored pixels. Returns the exact part kept."""
    from PIL import Image, ImageChops, JpegImagePlugin

    objects = _Document(document)
    width, height = objects.integer(xref, "Width"), objects.integer(xref, "Height")
    if width < 1 or height < 1:
        raise ValueError("No se puede recortar la imagen: su tamaño no es válido.")
    x0, y0 = min(width - 1, round(box[0] * width)), min(height - 1, round(box[1] * height))
    x1, y1 = max(x0 + 1, round(box[2] * width)), max(y0 + 1, round(box[3] * height))
    exact = (x0 / width, y0 / height, x1 / width, y1 / height)
    filters = re.findall(r"/(\w+)", objects.key(xref, "Filter")[1])
    last = filters[-1] if filters else ""
    source = document.xref_object(xref, compressed=True)
    changes: dict[str, str] = {}
    if last == "DCTDecode":
        # PyMuPDF converts some photos when it extracts them, so the stored bytes are preferred.
        encoded = document.xref_stream_raw(xref) if len(filters) == 1 else document.extract_image(xref)["image"]
        with Image.open(io.BytesIO(encoded)) as photo:
            part = photo.crop((x0, y0, x1, y1))
            options: dict[str, Any] = {"qtables": photo.quantization}
            sampling = JpegImagePlugin.get_sampling(photo)
            if sampling != -1:
                options["subsampling"] = sampling
            if photo.mode == "CMYK" and "adobe" not in photo.info:
                part = ImageChops.invert(part)  # Pillow inverts the values when it writes them.
            buffer = io.BytesIO()
            part.save(buffer, format="JPEG", **options)
        cropped = _new_object(document, source, buffer.getvalue(), "DCTDecode")
    else:
        if last == "JPXDecode":
            pixmap = fitz.Pixmap(document, xref)
            if pixmap.alpha:
                pixmap = fitz.Pixmap(pixmap, 0)
            data, stride, bits = pixmap.samples, pixmap.stride, 8 * pixmap.n
            width_in_file, components = pixmap.width, pixmap.n
            if (width_in_file, pixmap.height) != (width, height):
                raise ValueError("No se puede recortar la imagen: su tamaño no coincide con el declarado.")
            profile = objects.integer(xref, "ColorSpace/1/N") if objects.key(xref, "ColorSpace")[0] == "array" else 0
            if profile != components:
                changes["ColorSpace"] = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[components]
            changes.update({"BitsPerComponent": "8", "Decode": "null", "SMaskInData": "null"})
        else:
            data = document.xref_stream(xref) or b""
            depth = 1 if objects.key(xref, "ImageMask")[1] == "true" or last in {"CCITTFaxDecode", "JBIG2Decode"} else objects.integer(xref, "BitsPerComponent") or 8
            bits = len(data) // height * 8 // (width * depth) * depth
            stride = (width * bits + 7) // 8
            if not bits or not 0 <= len(data) - stride * height <= max(16, height):
                raise ValueError("No se puede recortar la imagen: sus datos están incompletos o usan un formato no compatible.")
        cropped = _new_object(document, source, _crop_rows(data, stride, bits, (x0, y0, x1, y1)))
    changes.update({"Width": str(x1 - x0), "Height": str(y1 - y0)})
    # Any of these may keep a copy of the whole picture.
    changes.update(dict.fromkeys(("Alternates", "Metadata", "PieceInfo", "OPI", "Thumb"), "null"))
    for key in ("SMask", "Mask"):
        kind, mask = objects.key(xref, key)
        if kind == "xref" and document.xref_is_stream(int(mask.split()[0])):
            changes[key] = f"{_crop_image(document, int(mask.split()[0]), exact)[0]} 0 R"
    for key, value in changes.items():
        document.xref_set_key(cropped, key, value)
    return cropped, exact


# ---------------------------------------------------------------- geometry of the edits

def _rect_matrix(rect: fitz.Rect) -> fitz.Matrix:
    return fitz.Matrix(rect.x1 - rect.x0, 0, 0, rect.y1 - rect.y0, rect.x0, rect.y0)


def _around(rect: fitz.Rect, matrix: fitz.Matrix) -> fitz.Matrix:
    x, y = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
    return _multiply((1, 0, 0, 1, -x, -y), matrix, (1, 0, 0, 1, x, y))


def _turn(angle: float) -> fitz.Matrix:
    """Clockwise as seen by the reader, like CSS."""
    radians = math.radians(angle)
    cosine, sine = round(math.cos(radians), 12), round(math.sin(radians), 12)
    return fitz.Matrix(cosine, sine, -sine, cosine, 0, 0)


def _upright(frame: fitz.Matrix, page_rotation: int) -> fitz.Matrix:
    """Same area, but starting at the corner that the reader sees closest to the top left, without mirroring."""
    a, b, c, d = tuple(frame)[:4]
    if a * d - b * c < 0:
        frame = _multiply(_MIRROR, frame)
    options = [frame]
    for _ in range(3):
        options.append(_multiply(_QUARTER_TURN, options[-1]))

    def level(option: fitz.Matrix) -> float:
        seen = _multiply(option, _turn(page_rotation))
        return seen.a / math.hypot(seen.a, seen.b)
    return max(options, key=lambda option: round(level(option), 6))


def _read_rect(value: Any, what: str) -> fitz.Rect:
    try:
        x, y, width, height = (float(value[key]) for key in ("x", "y", "width", "height"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Falta {what} de la imagen que se quiere modificar.") from exc
    if not all(map(math.isfinite, (x, y, width, height))) or width <= 0 or height <= 0:
        raise ValueError("El tamaño de una imagen debe ser mayor que cero.")
    return fitz.Rect(x, y, x + width, y + height)


def _similar(left: fitz.Rect, right: fitz.Rect, tolerance: float) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(left, right))


def _read_opacity(value: Any) -> float | None:
    if value is None:
        return None
    opacity = float(value)
    if not 0 <= opacity <= 1:
        raise ValueError("La opacidad de una imagen va de 0 a 1.")
    return opacity


def _read_crop(value: Any) -> dict[str, float] | None:
    if not value:
        return None
    if not isinstance(value, dict) or set(value) - set(_SIDES):
        raise ValueError("El recorte de una imagen admite left, top, right y bottom.")
    sides = {side: float(value.get(side) or 0) for side in _SIDES}
    if any(not 0 <= amount < 1 for amount in sides.values()) or sides["left"] + sides["right"] >= 1 or sides["top"] + sides["bottom"] >= 1:
        raise ValueError("El recorte de una imagen indica qué parte se quita de cada lado, de 0 a 1, y debe dejar algo visible.")
    return sides if any(sides.values()) else None


def is_unchanged(item: dict[str, Any]) -> bool:
    """True for an image that was selected but not modified."""
    payload = item.get("payload") or {}
    if payload.get("action", "move") != "move" or float(item.get("rotation") or 0) % 360 or payload.get("opacity") is not None:
        return False
    if any(payload.get(key) for key in ("flip_x", "flip_y", "crop", "matrix")) or "original_bounds" not in payload:
        return False
    return _similar(_read_rect(item.get("bounds"), "el cuadro"), _read_rect(payload["original_bounds"], "el cuadro original"), 0.05)


@dataclass
class _Edit:
    draw: ImageDraw
    delete: bool = False
    transform: fitz.Matrix = field(default_factory=lambda: fitz.Matrix(1, 1))  # Applied to the image and its clip, in editor coordinates.
    matrix: fitz.Matrix = field(default_factory=lambda: fitz.Matrix(1, 1))     # Final display matrix of the image.
    xref: int = 0          # Image object that takes its place, if any.
    alpha: float | None = None
    escape: bool = False   # The clip does not let it be drawn where it is now.


class ImageEditor:
    """Applies the image edits of an export to the resulting document."""

    def __init__(self, document: fitz.Document):
        self.document = document
        self.warnings: list[dict[str, Any]] = []
        self._assets: dict[str, _Asset] = {}
        self._fragments: dict[tuple[int, tuple[float, ...]], tuple[int, tuple[float, float, float, float]]] = {}
        self._private: dict[int, int] = {}
        self._wrapped: set[int] = set()
        self._discarded: dict[tuple[str, str, str], dict[bytes, tuple[int, Any]]] = {}
        self.placed: dict[int, fitz.Rect] = {}  # Final place of each edited image, by the identity of its edit.

    def _warn(self, page: fitz.Page, item: dict[str, Any], code: str, message: str) -> None:
        self.warnings.append({"page": page_number(page), "object_id": item.get("id"), "code": code, "message": message})

    # -------- edits of existing images

    def apply(self, page: fitz.Page, items: list[dict[str, Any]]) -> None:
        """Edit images of the page, whose content must still be the original one."""
        if not items:
            return
        draws = list_images(page)
        edits: list[_Edit] = []
        taken: set[int] = set()
        # The ones that carry an identifier choose first.
        for item in sorted(items, key=lambda entry: not (entry.get("payload") or {}).get("image_id")):
            draw = self._find(page, item, draws, taken)
            taken.add(draw.index)
            try:
                edits.append(self._plan(page, item, draw))
            except ValueError as exc:
                raise ValueError(f"Página {page_number(page)}, imagen {draw.id}: {exc}") from exc
            edit = edits[-1]
            if not edit.delete:
                # An image that was only moved keeps the clip that hides part of it.
                kept = draw.bounds if draw.visible and not edit.xref else None
                self.placed[id(item)] = _box(_points(edit.transform, tuple(kept))) if kept else _box(_points(edit.matrix))
            if draw.xref and (edit.delete or edit.xref):
                self._discarded.setdefault(self._shape(draw.xref), {}).setdefault(self._content(draw.xref), (page_number(page), item.get("id")))
        self._rewrite(page, edits)
        # The stored thumbnail would still show the previous image.
        if self.document.xref_get_key(page.xref, "Thumb")[0] != "null":
            self.document.xref_set_key(page.xref, "Thumb", "null")

    def _find(self, page: fitz.Page, item: dict[str, Any], draws: list[ImageDraw], taken: set[int]) -> ImageDraw:
        payload = item.get("payload") or {}
        original = _read_rect(payload["original_bounds"], "el cuadro original") if payload.get("original_bounds") else None
        identified = next((draw for draw in draws if draw.id == payload.get("image_id")), None)
        if identified and (original is None or _similar(identified.bounds, original, 1.5) or _similar(identified.full, original, 1.5)):
            if identified.index in taken:
                raise ValueError(f"Página {page_number(page)}: hay dos cambios distintos para la misma imagen ({identified.id}).")
            return identified
        if original is not None:
            for box in ("bounds", "full"):
                matches = [draw for draw in draws if draw.visible and _similar(getattr(draw, box), original, 1.5)]
                free = [draw for draw in matches if draw.index not in taken]
                if free:
                    if len(matches) > 1:
                        self._warn(page, item, "image_ambiguous", "Hay varias imágenes en el mismo lugar. Se modificó la que está más arriba.")
                    return free[-1]
        raise ValueError(f"Página {page_number(page)}: no se encontró la imagen original que se quiere modificar.")

    def _plan(self, page: fitz.Page, item: dict[str, Any], draw: ImageDraw) -> _Edit:
        payload = item.get("payload") or {}
        action = str(payload.get("action", "move"))
        if action not in {"move", "replace", "delete"}:
            raise ValueError(f"Acción de imagen no compatible: {action}")
        if action == "delete":
            return _Edit(draw, delete=True)
        blocked = draw.blocked()

        def require(name: str) -> None:
            if name in blocked:
                raise ValueError(blocked[name]["message"])

        transform = self._transform(page, item, draw)
        if not _is_identity(transform):
            require("move")
        edit = _Edit(draw, transform=transform, matrix=_multiply(draw.matrix, transform))
        if action == "replace":
            require("replace")
            fit = str(payload.get("fit") or ("fit" if payload.get("keep_proportion", True) else "stretch"))
            # Without tilt, only the visible part counts, so nothing of the new image ends up hidden.
            frame = draw.matrix if draw.tilted else _rect_matrix(draw.bounds if draw.visible else draw.full)
            frame = _multiply(_upright(frame, page.rotation), transform)
            edit.xref, edit.matrix = self._place(self._asset(payload.get("path")), frame, fit)
        crop = _read_crop(payload.get("crop"))
        if crop:
            require("crop")
            edit.xref, edit.matrix = self._crop(edit.xref or draw.xref or self._extract_inline(draw), edit.matrix, draw.matrix if action == "move" else edit.matrix, crop)
        opacity = _read_opacity(payload.get("opacity"))
        if opacity is not None and abs(opacity - draw.opacity) > 1e-4:
            require("opacity")
            edit.alpha = opacity / draw.outer_alpha if draw.outer_alpha else 1.0
            if edit.alpha > 1.0001:
                self._warn(page, item, "opacity_limited", f"La imagen está en un grupo semitransparente y no puede pasar del {round(draw.outer_alpha * 100)} % de opacidad.")
            edit.alpha = min(1.0, edit.alpha)
        edit.escape = self._needs_escape(page, edit)
        if not _box(_points(edit.matrix)).intersects(fitz.Rect(0, 0, page.cropbox.width * display_matrix(page).a, page.cropbox.height * display_matrix(page).a)):
            self._warn(page, item, "image_outside_page", "La imagen queda fuera de la página y no se verá.")
        return edit

    def _transform(self, page: fitz.Page, item: dict[str, Any], draw: ImageDraw) -> fitz.Matrix:
        payload = item.get("payload") or {}
        if payload.get("matrix"):
            try:
                target = fitz.Matrix(*(float(value) for value in payload["matrix"]))
                usable = len(payload["matrix"]) == 6 and all(map(math.isfinite, target)) and abs(target.a * target.d - target.b * target.c) > 1e-9
            except (TypeError, ValueError):
                usable = False
            if not usable:
                raise ValueError("La matriz de la imagen debe tener seis números y conservar algo de superficie.")
            return _multiply(_inverse(draw.matrix), target)
        before = _read_rect(payload["original_bounds"], "el cuadro original") if payload.get("original_bounds") else fitz.Rect(draw.bounds)
        after = _read_rect(item["bounds"], "el cuadro") if item.get("bounds") else before
        scale_x, scale_y = (after.x1 - after.x0) / (before.x1 - before.x0), (after.y1 - after.y0) / (before.y1 - before.y0)
        if abs((after.x1 - after.x0) - (before.x1 - before.x0)) < 0.01 and abs((after.y1 - after.y0) - (before.y1 - before.y0)) < 0.01:
            scale_x = scale_y = 1.0
        offset_x, offset_y = after.x0 - before.x0 * scale_x, after.y0 - before.y0 * scale_y
        if draw.tilted and abs(scale_x - scale_y) > 1e-9:
            # Different scales would turn a tilted picture into a rhomboid.
            uneven = abs(scale_x - scale_y) > 0.01 * max(scale_x, scale_y)
            scale_x = scale_y = min(scale_x, scale_y)
            offset_x = (after.x0 + after.x1) / 2 - (before.x0 + before.x1) / 2 * scale_x
            offset_y = (after.y0 + after.y1) / 2 - (before.y0 + before.y1) / 2 * scale_y
            if uneven:
                self._warn(page, item, "proportion_kept", "La imagen está inclinada, así que se cambió de tamaño sin deformarla y se centró en su cuadro.")
        result = fitz.Matrix(scale_x, 0, 0, scale_y, offset_x, offset_y)
        if payload.get("flip_x") or payload.get("flip_y"):
            result = _multiply(result, _around(after, fitz.Matrix(-1 if payload.get("flip_x") else 1, 0, 0, -1 if payload.get("flip_y") else 1, 0, 0)))
        angle = float(item.get("rotation") or 0) % 360
        return _multiply(result, _around(after, _turn(angle))) if angle else result

    @staticmethod
    def _needs_escape(page: fitz.Page, edit: _Edit) -> bool:
        if _is_identity(edit.transform):
            return False
        state = edit.draw.state
        if state.mask:
            return True
        if state.clip is None:
            return False
        clip = _box(_points(display_matrix(page), tuple(state.clip)))
        return not (state.plain_clip and _inside(edit.draw.full, clip) and _inside(_box(_points(edit.matrix)), clip))

    def _asset(self, value: Any) -> _Asset:
        path = Path(str(value or ""))
        if not value or not path.is_file():
            raise FileNotFoundError(f"No se encontro la imagen: {path}")
        key = str(path.resolve())
        if key not in self._assets:
            self._assets[key] = _load_asset(self.document, path)
        return self._assets[key]

    def _place(self, asset: _Asset, frame: fitz.Matrix, fit: str) -> tuple[int, fitz.Matrix]:
        """Fit an image file into a frame. Returns the image object and its display matrix."""
        if fit not in _FITS:
            raise ValueError(f"Ajuste de imagen no compatible: {fit}. Usa {', '.join(_FITS)}.")
        if fit == "stretch":
            return asset.xref, _multiply(asset.orientation, frame)
        width, height = math.hypot(frame.a, frame.b), math.hypot(frame.c, frame.d)
        scales = width / asset.width, height / asset.height
        scale = min(scales) if fit == "fit" else max(scales)
        share_x, share_y = asset.width * scale / width, asset.height * scale / height
        matrix = _multiply(asset.orientation, (share_x, 0, 0, share_y, (1 - share_x) / 2, (1 - share_y) / 2), frame)
        if fit == "fit" or share_x < 1.0005 and share_y < 1.0005:
            return asset.xref, matrix
        kept = fitz.Rect((1 - 1 / share_x) / 2, (1 - 1 / share_y) / 2, (1 + 1 / share_x) / 2, (1 + 1 / share_y) / 2)
        xref, _ = self._fragment(asset.xref, _box(_points(_inverse(asset.orientation), tuple(kept))))
        # The cut falls between whole pixels, so it is stretched by less than one to match the frame.
        return xref, _multiply(asset.orientation, frame)

    def _fragment(self, xref: int, box: Any) -> tuple[int, tuple[float, float, float, float]]:
        key = (xref, tuple(round(value, 6) for value in box))
        if key not in self._fragments:
            self._fragments[key] = _crop_image(self.document, xref, tuple(box))  # type: ignore[arg-type]
        return self._fragments[key]

    def _crop(self, xref: int, matrix: fitz.Matrix, seen: fitz.Matrix, sides: dict[str, float]) -> tuple[int, fitz.Matrix]:
        """Remove part of an image. ``seen`` is the placement in which the sides were chosen."""
        a, b, c, d = tuple(seen)[:4]
        if abs(a) >= abs(b):
            left, right = ("left", "right") if a > 0 else ("right", "left")
            top, bottom = ("top", "bottom") if d > 0 else ("bottom", "top")
        else:
            left, right = ("top", "bottom") if b > 0 else ("bottom", "top")
            top, bottom = ("left", "right") if c > 0 else ("right", "left")
        xref, (x0, y0, x1, y1) = self._fragment(xref, (sides[left], sides[top], 1 - sides[right], 1 - sides[bottom]))
        return xref, _multiply((x1 - x0, 0, 0, y1 - y0, x0, y0), matrix)

    def _extract_inline(self, draw: ImageDraw) -> int:
        """Turn an image written inside the content stream into an image object."""
        header, data = draw.op.data or (b"", b"")
        fields = _inline_fields(header)
        fields.pop("Length", None)
        space = fields.get("ColorSpace", "")
        if space.startswith("/") and not space.startswith("/Device"):
            kind, value = self.document.xref_get_key(draw.stream.owner, f"{draw.stream.resources}/ColorSpace/{space[1:]}")
            if kind != "null":
                fields["ColorSpace"] = value
        xref = self.document.get_new_xref()
        self.document.update_object(xref, "<</Type/XObject/Subtype/Image" + "".join(f"/{key} {value}" for key, value in fields.items() if key not in {"Filter", "DecodeParms"}) + ">>")
        self.document.update_stream(xref, data, compress=0)
        for key in ("Filter", "DecodeParms"):
            if key in fields:
                self.document.xref_set_key(xref, key, fields[key])
        return xref

    # -------- rewriting of content streams

    def _rewrite(self, page: fitz.Page, edits: list[_Edit]) -> None:
        to_display = display_matrix(page)
        by_stream: dict[_Stream, list[_Edit]] = {}
        children: dict[_Stream, list[_Stream]] = {}
        escaping: set[_Stream] = set()
        for edit in edits:
            by_stream.setdefault(edit.draw.stream, []).append(edit)
            stream = edit.draw.stream
            while True:
                if edit.escape:
                    escaping.add(stream)
                if stream.parent is None:
                    break
                siblings = children.setdefault(stream.parent.stream, [])
                if stream not in siblings:
                    siblings.append(stream)
                stream = stream.parent.stream
        root = stream

        def outer_clip(stream: _Stream) -> bytes:
            """Instructions that repeat, from inside a form, the clips it was drawn with."""
            if stream.parent is None:
                return b""
            above = stream.parent
            reach = _multiply(stream.base, _inverse(above.stream.base))
            code = _cm(_inverse(reach)) + outer_clip(above.stream) + _replay(above.levels, {"cm", "clip"}) + _cm(stream.matrix)
            if stream.bbox:
                code += b"%.6f %.6f %.6f %.6f re W n " % (stream.bbox.x0, stream.bbox.y0, stream.bbox.x1 - stream.bbox.x0, stream.bbox.y1 - stream.bbox.y0)
            return code

        def build(stream: _Stream) -> tuple[bytes, int]:
            resources = self._copy_resources(stream.owner, stream.resources)
            wrap = stream in escaping
            pieces: list[tuple[int, int, bytes]] = [(op.start, op.end, b"") for op in stream.stray] if wrap else []
            released: Counter[bytes] = Counter()
            for child in children.get(stream, []):
                draw = child.parent
                assert draw is not None
                name = self._add_resource(resources, "XObject", clone(child))
                paint = b"/%s Do" % name
                if child in escaping:
                    paint = b"Q " * len(draw.levels) + b"q " + _replay(draw.levels, None, {"clip"}) + paint + b" Q " + _reopen(draw.levels, outer_clip(stream))
                pieces.append((draw.op.start, draw.op.end, paint))
                released[draw.op.args[-1]] += 1
            for edit in by_stream.get(stream, []):
                draw = edit.draw
                if draw.xref and (edit.delete or edit.xref):
                    released[draw.op.args[-1]] += 1
                if edit.delete:
                    pieces.append((draw.op.start, draw.op.end, b""))
                    continue
                paint = b"/%s Do" % self._add_resource(resources, "XObject", edit.xref) if edit.xref else stream.content[draw.op.start:draw.op.end]
                if edit.alpha is not None:
                    paint = b"/%s gs " % self._add_opacity(resources, edit.alpha) + paint
                target = _multiply(_UNIT_FLIP, edit.matrix, _inverse(to_display))
                if edit.escape:
                    moved = _multiply(to_display, edit.transform, _inverse(to_display))
                    carried = _multiply(stream.base, moved, _inverse(stream.base))
                    placed = _cm(_multiply(target, _inverse(_multiply(draw.state.ctm, moved))))
                    paint = (b"Q " * len(draw.levels) + b"q " + _cm(carried) + outer_clip(stream) + _replay(draw.levels) + placed + paint + b" Q " + _reopen(draw.levels, outer_clip(stream)))
                else:
                    placed = _cm(_multiply(target, _inverse(draw.state.ctm)))
                    if placed or edit.alpha is not None:
                        paint = b"q " + placed + paint + b" Q"
                pieces.append((draw.op.start, draw.op.end, paint))
            self._forget(resources, stream, released)
            result, position = [], 0
            for start, end, code in sorted(pieces):
                result.extend((stream.content[position:start], b" ", code, b" "))
                position = end
            result.append(stream.content[position:])
            content = b"".join(result)
            if wrap:
                content = b"q " + outer_clip(stream) + b"\n" + content + b"\n" + b"Q " * stream.open_levels
            return content, resources

        def clone(stream: _Stream) -> int:
            content, resources = build(stream)
            source = self.document.xref_object(stream.xref, compressed=True)
            xref = _new_object(self.document, source, content)
            self.document.xref_set_key(xref, "Resources", f"{resources} 0 R")
            if stream in escaping and stream.bbox:
                area = fitz.Rect(stream.bbox)
                inside = _multiply(_inverse(to_display), _inverse(stream.base))
                for edit in edits:
                    if edit.escape and _within(edit.draw.stream, stream):
                        reach = _box(_points(_multiply(edit.matrix, inside)))
                        area = fitz.Rect(min(area.x0, reach.x0 - 1), min(area.y0, reach.y0 - 1), max(area.x1, reach.x1 + 1), max(area.y1, reach.y1 + 1))
                self.document.xref_set_key(xref, "BBox", "[" + " ".join(f"{value:.6f}" for value in area) + "]")
            return xref

        content, resources = build(root)
        self.document.xref_set_key(page.xref, "Contents", f"{_new_object(self.document, '<<>>', content)} 0 R")
        self.document.xref_set_key(page.xref, "Resources", f"{resources} 0 R")
        self._private[page.xref] = resources

    def _copy_resources(self, owner: int, path: str) -> int:
        """Own copy of a resource dictionary, because several pages may share the original."""
        document = self.document

        def text(xref: int, key: str) -> str:
            kind, value = document.xref_get_key(xref, key)
            return document.xref_object(int(value.split()[0]), compressed=True) if kind == "xref" else value if kind == "dict" else "<<>>"

        copy = document.get_new_xref()
        document.update_object(copy, text(owner, path))
        for category in ("XObject", "ExtGState"):
            document.xref_set_key(copy, category, text(copy, category))
        return copy

    def _add_resource(self, resources: int, category: str, value: int | str) -> bytes:
        prefix = "EvIm" if category == "XObject" else "EvGs"
        number = 0
        while self.document.xref_get_key(resources, f"{category}/{prefix}{number}")[0] != "null":
            number += 1
        self.document.xref_set_key(resources, f"{category}/{prefix}{number}", f"{value} 0 R" if isinstance(value, int) else value)
        return f"{prefix}{number}".encode()

    def _add_opacity(self, resources: int, alpha: float) -> bytes:
        return self._add_resource(resources, "ExtGState", f"<</Type/ExtGState/ca {alpha:.4f}>>")

    def _forget(self, resources: int, stream: _Stream, released: Counter[bytes]) -> None:
        """Drop the names that the stream no longer uses, so that their data leaves the file."""
        used = Counter(op.args[-1] for op in stream.operations if op.name == b"Do" and op.args and op.args[-1])
        for raw in released:
            if used[raw] > released[raw]:
                continue
            if any(self._borrows(stream, name) for name in used if name != raw):
                continue
            try:
                self.document.xref_set_key(resources, f"XObject/{_name(raw)}", "null")
            except ValueError:
                pass  # A name with unusual characters. It stays listed, which has no visible effect.

    def _borrows(self, stream: _Stream, raw: bytes) -> bool:
        """Old files have forms without resources, which take the ones of the page."""
        kind, value = self.document.xref_get_key(stream.owner, f"{stream.resources}/XObject/{_name(raw)}")
        if kind != "xref":
            return False
        xref = int(value.split()[0])
        return self.document.xref_get_key(xref, "Subtype")[1] == "/Form" and self.document.xref_get_key(xref, "Resources")[0] == "null"

    # -------- new images

    def insert(self, page: fitz.Page, rect: fitz.Rect, path: Any, *, angle: float = 0, fit: str = "fit", opacity: float = 1, upright: bool = True,
               crop: Any = None, flip_x: bool = False, flip_y: bool = False) -> None:
        """Draw an image file over the page, upright as the reader sees the page.

        ``crop``, ``flip_x`` and ``flip_y`` mean the same as when an image of the page is replaced: the sides
        of the crop are the ones seen on the page once the image is flipped and turned.
        """
        sides = _read_crop(crop)
        cut = bool(sides) or fit == "fill"
        # A cut image gets a copy of its own, so that the complete one can be taken out afterwards.
        asset = _load_asset(self.document, Path(str(path))) if cut else self._asset(path)
        frame = _upright(_rect_matrix(rect), page.rotation) if upright else _rect_matrix(rect)
        if flip_x or flip_y:
            frame = _multiply(frame, _around(rect, fitz.Matrix(-1 if flip_x else 1, 0, 0, -1 if flip_y else 1, 0, 0)))
        if angle % 360:
            frame = _multiply(frame, _around(rect, _turn(angle)))
        xref, matrix = self._place(asset, frame, fit)
        document = self.document
        leftovers = {asset.xref, xref} if cut else set()
        if sides:
            xref, matrix = self._crop(xref, matrix, matrix, sides)
        for leftover in leftovers - {xref}:
            kind, mask = document.xref_get_key(leftover, "SMask")
            for number in [leftover] + ([int(mask.split()[0])] if kind == "xref" else []):
                # Files saved without optimizing keep even the objects that nothing uses.
                document.update_stream(number, b"", compress=0)
                document.update_object(number, "<<>>")
        if document.xref_get_key(page.xref, "Resources") != ("xref", f"{self._private.get(page.xref, 0)} 0 R"):
            owner, location = _Document(document).object_resources(page.xref) or (page.xref, "Resources")
            self._private[page.xref] = self._copy_resources(owner, location)
            document.xref_set_key(page.xref, "Resources", f"{self._private[page.xref]} 0 R")
        resources = self._private[page.xref]
        code = b"q " + (b"/%s gs " % self._add_opacity(resources, opacity) if opacity < 1 else b"")
        code += _cm(_multiply(_UNIT_FLIP, matrix, _inverse(display_matrix(page)))) + b"/%s Do Q\n" % self._add_resource(resources, "XObject", xref)
        if page.xref not in self._wrapped:
            # Whatever scale or colour the page leaves set at its end must not affect the new image.
            self._wrapped.add(page.xref)
            if page.get_contents():
                page.wrap_contents()
                opening, closing = (_new_object(document, "<<>>", part) for part in (b"q\n", b"\nQ\n"))
                self._set_contents(page, [opening, *page.get_contents(), closing])
        self._set_contents(page, [*page.get_contents(), _new_object(document, "<<>>", code)])

    def _set_contents(self, page: fitz.Page, xrefs: list[int]) -> None:
        self.document.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{xref} 0 R" for xref in xrefs) + "]")

    # -------- end of the export

    def _shape(self, xref: int) -> tuple[str, str, str]:
        """Quick comparison that avoids reading every image of the document."""
        width, height, length = (self.document.xref_get_key(xref, key)[1] for key in ("Width", "Height", "Length"))
        return width, height, length

    def _content(self, xref: int) -> bytes:
        return hashlib.blake2b(self.document.xref_stream_raw(xref) or b"").digest()

    def finish(self) -> None:
        """Make sure that the removed images are not left listed, without being drawn, in other pages.

        Copying pages may duplicate an image, so the copies are recognized by their content.
        """
        if not self._discarded:
            return
        document = self.document
        objects = _Document(document)
        entries: dict[tuple[int, str], bytes] = {}
        drawn: set[tuple[int, str]] = set()
        remaining: set[bytes] = set()
        for page in document:
            for entry in page.get_images(full=True):
                xref, name, form = int(entry[0]), str(entry[7]), int(entry[9])
                candidates = self._discarded.get(self._shape(xref))
                content = self._content(xref) if candidates else b""
                if not candidates or content not in candidates:
                    continue
                location = objects.object_resources(form or page.xref)
                if location is None:
                    remaining.add(content)
                    continue
                owner, path = location
                kind, value = objects.key(owner, path)
                if kind == "xref":
                    owner, path = int(value.split()[0]), ""
                key = (owner, f"{path}/XObject/{name}".lstrip("/"))
                entries[key] = content
                code = document.xref_stream(form) if form else page.read_contents()
                if any(op.name == b"Do" and op.args and op.args[-1] and _name(op.args[-1]) == name for op in _operations(code or b"")):
                    drawn.add(key)
        for (owner, path), content in entries.items():
            if (owner, path) in drawn:
                remaining.add(content)
                continue
            try:
                document.xref_set_key(owner, path, "null")
            except ValueError:
                remaining.add(content)
        for number, object_id in (found for group in self._discarded.values() for content, found in group.items() if content in remaining):
            self.warnings.append({
                "page": number, "object_id": object_id, "code": "image_still_in_file",
                "message": "La imagen original completa sigue dentro del archivo porque aparece en otro lugar del documento.",
            })


def _within(stream: _Stream, ancestor: _Stream) -> bool:
    while stream is not ancestor:
        if stream.parent is None:
            return False
        stream = stream.parent.stream
    return True


def _replay(levels: list[list[tuple[str, bytes]]], only: set[str] | None = None, skip: Iterable[str] = ()) -> bytes:
    """Instructions that rebuild the graphics state in effect at some point of a stream."""
    return b"".join(code + b" " for level in levels for key, code in level if (only is None or key in only) and key not in skip)


def _reopen(levels: list[list[tuple[str, bytes]]], clip: bytes) -> bytes:
    """Return to the same nesting and state, for the instructions that follow. ``clip`` is the inherited one."""
    return b"q " + clip + b"q ".join(_replay([level]) for level in levels)


def expand_scope(items: list[dict[str, Any]], page_specs: list[dict[str, Any]], source_of: Any) -> list[dict[str, Any]]:
    """Turn a change of every occurrence of an image (``scope: "all"``) into one change per occurrence.

    ``source_of`` returns the document and page number that a page of the result comes from, or None.
    An occurrence with a change of its own keeps it.
    """
    chosen = [item for item in items if item.get("type") == "edit_image" and (item.get("payload") or {}).get("scope", "one") != "one"]
    if not chosen:
        return items
    inspectors: dict[int, ImageInspector] = {}
    draws: dict[tuple[int, int], list[ImageDraw]] = {}

    def images(document: fitz.Document, index: int) -> list[ImageDraw]:
        key = (id(document), index)
        if key not in draws:
            draws[key] = list_images(document[index])
        return draws[key]

    def locate(item: dict[str, Any]) -> tuple[fitz.Document, int] | None:
        found = source_of(str(item.get("page_id")))
        if found is None:
            return None
        document, index = found
        try:
            return document, ImageEditor(document)._find(document[index], item, images(document, index), set()).index
        except ValueError:
            return None

    explicit = {(str(item.get("page_id")), found[1]) for item in items
                if item.get("type") == "edit_image" and item not in chosen and not is_unchanged(item) and (found := locate(item))}
    result = [item for item in items if item not in chosen]
    for item in chosen:
        payload = item["payload"]
        if payload["scope"] != "all":
            raise ValueError(f"Alcance de imagen no compatible: {payload['scope']}. Usa one o all.")
        if payload.get("matrix") or item.get("bounds") and payload.get("original_bounds") and not _similar(
                _read_rect(item["bounds"], "el cuadro"), _read_rect(payload["original_bounds"], "el cuadro original"), 0.05):
            raise ValueError("Mover o cambiar de tamaño todas las apariciones de una imagen a la vez no es posible. Hazlo en cada una.")
        found = locate(item)
        if found is None:
            raise ValueError("No se encontró la imagen original que se quiere modificar en todo el documento.")
        document, position = found
        inspector = inspectors.setdefault(id(document), ImageInspector(document))
        wanted = inspector.identity(images(document, source_of(str(item.get("page_id")))[1])[position])
        for spec in page_specs:
            page_id = str(spec.get("id"))
            origin = source_of(page_id)
            if origin is None or origin[0] is not document:
                continue
            for draw in images(document, origin[1]):
                if (page_id, draw.index) in explicit or inspector.identity(draw) != wanted:
                    continue
                box = _bounds(draw.bounds if draw.visible else draw.full)
                if not box["width"] or not box["height"]:
                    continue
                explicit.add((page_id, draw.index))
                result.append({**item, "page_id": page_id, "bounds": box, "payload": {**payload, "scope": "one", "image_id": draw.id, "original_bounds": box}})
    return result
