"""Changes existing text of a PDF page without touching anything else.

Removing: only the letters of the edited spans are taken out, one by one, and the page is compared
with its previous state afterwards. Writing: the text goes into the content stream with the original
font, spacing, scale, outline and transparency. Whatever has to be adjusted is reported as a warning.

Warnings are dictionaries with `page` (from 1), `object_id`, `code` and `message`, plus details that
depend on the code.
"""

from __future__ import annotations

import math
import re
import unicodedata
import zlib
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
from typing import Any, Callable, Iterator

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from .pdf_text_fonts import LIGATURES, Face, blank_codes, font_catalog, page_number, plain_font_name, probe_font, standard_font, subset_font, substitute_paths


MINIMUM_SCALE = 0.6
MINIMUM_SIZE = 4.0
DIRECTION_REASON = "el texto está inclinado o es vertical, y todavía no se puede reescribir sin enderezarlo"
ANNOTATION_REASON = "el texto pertenece a una anotación, un sello o un campo de formulario"
_COMPLEX = {"R", "AL", "AN"}


def make_warning(page: int, object_id: Any, code: str, message: str, **details: Any) -> dict[str, Any]:
    """The shape shared by the app, MCP and the command line. `page` starts at 1."""
    return {"page": page, "object_id": str(object_id) if object_id is not None else None, "code": code, "message": message, **details}


def needs_shaping(text: str) -> bool:
    """Scripts whose letters change shape or order, which cannot be written one after another."""
    return any(unicodedata.bidirectional(character) in _COMPLEX or 0x0900 <= ord(character) <= 0x0DFF or 0x0E00 <= ord(character) <= 0x109F
               or 0x1780 <= ord(character) <= 0x18AF or 0x0300 <= ord(character) <= 0x036F for character in text)


def is_upright(direction: Any, writing_mode: int = 0, tolerance: float = 0.02) -> bool:
    return not writing_mode and direction[0] > 0 and abs(direction[1]) <= tolerance


@contextmanager
def links_kept(page: fitz.Page) -> Iterator[None]:
    """Redactions delete every link they touch, so links stay out of the page while they run."""
    document = page.parent
    kind, value = document.xref_get_key(page.xref, "Annots")
    owner, key = page.xref, "Annots"
    if kind == "xref":
        value = document.xref_object(int(value.split()[0]), compressed=True)
    references = re.findall(r"(\d+) 0 R", value) if kind != "null" else []
    links = [item for item in references if document.xref_get_key(int(item), "Subtype")[1] == "/Link"]
    if not links:
        yield
        return
    document.xref_set_key(owner, key, "[" + " ".join(f"{item} 0 R" for item in references if item not in links) + "]")
    try:
        yield
    finally:
        # The annotations that are still there keep their order around the links.
        kind, value = document.xref_get_key(owner, key)
        present = re.findall(r"(\d+) 0 R", value) if kind == "array" else []
        merged = [item for item in references if item in links or item in present] + [item for item in present if item not in references]
        document.xref_set_key(owner, key, "[" + " ".join(f"{item} 0 R" for item in merged) + "]")


@dataclass
class Letter:
    text: str
    area: tuple[float, float, float, float]
    origin: tuple[float, float]
    size: float
    height: float  # Font size measured vertically. `size` also depends on the horizontal scale.
    font: str
    color: int
    upright: bool
    span: int

    @cached_property
    def box(self) -> fitz.Rect:
        """Built only for the letters that need it, because a page has thousands."""
        return fitz.Rect(self.area)


@dataclass
class Look:
    """How the original text was painted, apart from its font, size and colour."""

    origin: tuple[float, float]
    size: float
    font: str
    color: int
    end: float = 0.0  # Right edge of its last letter.
    stretch: float = 1.0  # Height divided by size.
    scale: float = 1.0
    skew: float = 0.0
    tracking: float = 0.0  # Extra space between letters, relative to the size.
    word_gap: float = 0.0  # Extra width of the spaces, relative to the size.
    fill: bool = True
    stroke: tuple[float, ...] | None = None
    line_width: float = 1.0
    opacity: float = 1.0
    hidden: bool = False


@dataclass
class Glyph:
    text: str
    code: bytes | None  # None for a gap that the font has no code for.
    advance: float
    face: Face
    look: Look
    size: float
    color: int
    rise: float
    extra: float = 0.0  # Added to the width of a space, relative to the size.


class _Places:
    """Values by position on the page, found with a small tolerance."""

    def __init__(self) -> None:
        self.cells: dict[tuple[int, int], list[tuple[float, float, Any]]] = {}

    def add(self, point: Any, value: Any) -> None:
        self.cells.setdefault((math.floor(point[0]), math.floor(point[1])), []).append((point[0], point[1], value))

    def near(self, point: Any, tolerance: float = 0.3) -> list[tuple[float, float, Any]]:
        x, y = point[0], point[1]
        return [
            entry for column in range(math.floor(x - tolerance), math.floor(x + tolerance) + 1)
            for row in range(math.floor(y - tolerance), math.floor(y + tolerance) + 1)
            for entry in self.cells.get((column, row), []) if abs(entry[0] - x) <= tolerance and abs(entry[1] - y) <= tolerance
        ]


def _read_letters(page: fitz.Page) -> list[Letter]:
    """Letters of the page itself. Those of annotations and form fields belong to other objects."""
    letters = []
    counter = 0
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        text = page.get_displaylist(annots=0).get_textpage(fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
        raw = (text if hasattr(text, "extractRAWDICT") else fitz.TextPage(text)).extractRAWDICT()
    finally:
        if rotation:
            page.set_rotation(rotation)
    for block in raw["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                counter += 1
                upright = is_upright(line["dir"], line.get("wmode", 0))
                reach = (span.get("ascender") or 0) - (span.get("descender") or 0)
                for item in span["chars"]:
                    if item.get("synthetic"):
                        continue
                    area = tuple(item["bbox"])
                    height = (area[3] - area[1]) / reach if upright and reach > 0.1 else span["size"]
                    letters.append(Letter(item["c"], area, tuple(item["origin"]), span["size"], height, span["font"], span["color"], upright, counter))
    return letters


def content_origins(page: fitz.Page) -> set[tuple[int, int]] | None:
    """Rounded places of the page's own letters, or None if there is nothing else on the page."""
    if page.first_annot is None and page.first_widget is None:
        return None
    return {(round(letter.origin[0]), round(letter.origin[1])) for letter in _read_letters(page)}


def _painted(page: fitz.Page) -> list[tuple[str, float, float, str, tuple[float, ...]]]:
    """Every visible or hidden letter with its place, font and colour, to compare two states of a page."""
    return [
        (chr(item[0]), item[2][0], item[2][1], span["font"], tuple(round(value, 2) for value in span["color"] or ()))
        for span in page.get_texttrace() for item in span["chars"] if item[0] > 32 and not chr(item[0]).isspace()
    ]


def _difference(before: list[tuple[Any, ...]], after: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """Letters of `before` that `after` no longer has in the same place and with the same look."""
    places = _Places()
    for entry in after:
        places.add(entry[1:3], [entry, False])
    missing = []
    for entry in before:
        match = next((found for *_, found in places.near(entry[1:3]) if not found[1] and found[0][0] == entry[0] and found[0][3:] == entry[3:]), None)
        if match:
            match[1] = True
        else:
            missing.append(entry)
    return missing


def _color_number(values: Any) -> int:
    channels = [round(float(value) * 255) for value in values or (0, 0, 0)]
    return (channels[0] << 16) + (channels[1] << 8) + channels[2] if len(channels) == 3 else 0


def _bounds_rect(bounds: dict[str, Any]) -> fitz.Rect:
    return fitz.Rect(bounds["x"], bounds["y"], bounds["x"] + bounds["width"], bounds["y"] + bounds["height"])


def _to_content(page: fitz.Page) -> fitz.Matrix:
    """From the coordinates of the upright page to those of its content.

    PyMuPDF leaves the crop out of its own matrix while the page is rotated.
    """
    rotation = page.rotation
    if not rotation:
        return ~page.transformation_matrix
    page.set_rotation(0)
    try:
        return ~page.transformation_matrix
    finally:
        page.set_rotation(rotation)


class PageTextEditor:
    """Text changes of one page of the exported copy."""

    def __init__(self, page: fitz.Page, source: fitz.Document | None, source_index: int, allow_substitutes: bool, warnings: list[dict[str, Any]], cache: dict[Any, Any]) -> None:
        self.page = page
        self.source = source
        self.source_index = source_index
        self.allow_substitutes = allow_substitutes
        self.warnings = warnings
        self.cache = cache  # Fonts already measured during this export.
        self.looks: dict[int, list[Look]] = {}
        self.shared: set[int] = set()  # Edits whose place also belongs to another edit.
        self.pending: dict[int, list[fitz.Rect]] = {}
        self.originals: dict[int, list[Letter]] = {}  # Visible letters that each edit replaces.
        # Unused fonts leave the page resources when text is removed, so they are listed before that.
        copies = {key: xref for xref, _, key in font_catalog(page)}
        originals = font_catalog(source[source_index]) if source is not None else []
        self.fonts = {xref: copies[key] for xref, _, key in originals if key in copies}
        self.font_names = {xref: name for xref, name, _ in originals}
        self.placed: dict[int, tuple[fitz.Rect, float]] = {}  # Final area and size of each text, by the identity of its edit.
        self.scratch: fitz.Document | None = None
        self.picture: Any = None  # The page after the last text was written.

    def close(self) -> None:
        if self.scratch is not None:
            self.scratch.close()

    # -- Removing -------------------------------------------------------------------------------

    def remove(self, items: list[dict[str, Any]], hidden: bool = False) -> None:
        """Take the original letters of these edits out of the page, and nothing else."""
        if not items:
            return
        page = self.page
        letters = _read_letters(page)
        chosen: set[int] = set()
        owned: list[tuple[dict[str, Any], set[int]]] = []
        for item in items:
            payload = item.get("payload") or {}
            areas = [_bounds_rect(bounds) for bounds in payload.get("original_bounds") or [item.get("bounds")]]
            own = {index for area in areas for index in self._letters_in(letters, area)}
            if payload.get("original_bounds") and str(payload.get("original_text", "")).strip() and not own:
                raise ValueError(f"No se encontró en la página {page_number(page)} el texto original que se quiere modificar. Puede pertenecer a una anotación o a un campo de formulario.")
            if str(payload.get("text", "")).strip() and any(not letters[index].upright for index in own) and not hidden:
                raise ValueError(f"No se puede modificar «{self._sample(letters, own)}» en la página {page_number(page)}: {DIRECTION_REASON}. Sí se puede eliminar.")
            self.pending[id(item)] = areas
            self.originals[id(item)] = [letters[index] for index in sorted(own) if letters[index].text.strip()]
            owned.append((item, own))
            chosen |= own
        for item, own in owned:
            doubles = self._doubles(letters, own) - chosen
            chosen |= doubles
            self.looks[id(item)] = self._describe(letters, own | doubles)
            if any(own & other for candidate, other in owned if candidate is not item):
                self.shared.add(id(item))
        if not chosen:
            return
        visible = [index for index in sorted(chosen) if letters[index].text.strip()]
        others = [letter for index, letter in enumerate(letters) if index not in chosen and letter.text.strip()]
        marks = self._marks(letters, visible, others)
        before = _painted(page)
        picture = self._picture()
        with links_kept(page):
            for mark in marks:
                page.add_redact_annot(mark, fill=None, cross_out=False)
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        self._check_removal(before, picture, [letters[index] for index in visible])

    @staticmethod
    def _letters_in(letters: list[Letter], area: fitz.Rect) -> set[int]:
        """Letters of the span with that box. A box drawn by hand takes the letters whose centre is inside."""
        exact, inside = set(), set()
        left, top, right, bottom = area.x0 - 0.5, area.y0, area.x1 + 0.5, area.y1
        for index, letter in enumerate(letters):
            x0, y0, x1, y1 = letter.area
            if not left <= (x0 + x1) / 2 <= right:
                continue
            if abs(y0 - top) <= 0.75 and abs(y1 - bottom) <= 0.75:
                exact.add(index)
            elif top <= (y0 + y1) / 2 <= bottom:
                inside.add(index)
        return exact or inside

    @staticmethod
    def _doubles(letters: list[Letter], own: set[int]) -> set[int]:
        """Shadows and fake bold repeat the same letters almost in the same place."""
        places = _Places()
        for index in own:
            if letters[index].text.strip():
                places.add(letters[index].origin, letters[index])
        return {index for index, letter in enumerate(letters) if index not in own and any(
            found.text == letter.text and abs(found.size - letter.size) < 0.1 for *_, found in places.near(letter.origin, letter.size * 0.12))}

    @staticmethod
    def _sample(letters: list[Letter], chosen: set[int]) -> str:
        text = "".join(letters[index].text for index in sorted(chosen))
        return text if len(text) <= 40 else text[:39] + "…"

    def _marks(self, letters: list[Letter], chosen: list[int], others: list[Letter]) -> list[fitz.Rect]:
        """Hairlines that cross every chosen letter and no other one.

        The boxes of letters overlap those of the lines above and below when lines are close together,
        so the height of each hairline depends on what surrounds the letter.
        """
        area = fitz.Rect()
        for index in chosen:
            area |= letters[index].box
        near = [letter.box + (-0.06, -0.06, 0.06, 0.06) for letter in others if letter.box.intersects(area)]
        marks: list[fitz.Rect] = []
        previous: tuple[int, float, float] | None = None  # Span, baseline share and centre of the last letter.
        for index in chosen:
            letter = letters[index]
            box = letter.box
            obstacles = [other for other in near if other.intersects(box)]

            def clear(mark: fitz.Rect) -> bool:
                return not any(other.x0 < mark.x1 and other.x1 > mark.x0 and other.y0 < mark.y1 and other.y1 > mark.y0 for other in obstacles)

            if not letter.upright:
                shares = [(x, y) for y in (0.5, 0.35, 0.65, 0.2, 0.8) for x in (0.5, 0.35, 0.65, 0.2, 0.8)]
                points = [(fitz.Point(box.x0 + box.width * x, box.y0 + box.height * y), None) for x, y in shares]
            else:
                points = [
                    (fitz.Point(box.x0 + box.width * x, letter.origin[1] - letter.height * y), y)
                    for x in (0.5, 0.3, 0.7, 0.15, 0.85) for y in (0.15, 0.1, 0.25, 0.35, 0.05, 0.45, 0.55, 0.65, 0.0, -0.05, 0.75, -0.12)
                    if box.y0 < letter.origin[1] - letter.height * y < box.y1
                ]
            found = next(((point, share) for point, share in points if clear(fitz.Rect(point.x - 0.03, point.y - 0.01, point.x + 0.03, point.y + 0.01))), None)
            if found is None:
                raise ValueError(
                    f"No se puede modificar «{self._sample(letters, set(chosen))}» en la página {page_number(self.page)}: otro texto ocupa exactamente el mismo lugar y también se borraría."
                )
            point, share = found
            mark = fitz.Rect(point.x - 0.03, point.y - 0.01, point.x + 0.03, point.y + 0.01)
            if share is not None and previous and previous[0] == letter.span and previous[1] == share and marks[-1].x0 < mark.x0 and abs(marks[-1].y0 - mark.y0) < 0.005:
                joined = marks[-1] | mark
                if not any(other.x0 < joined.x1 and other.x1 > joined.x0 and other.y0 < joined.y1 and other.y1 > joined.y0 for other in near):
                    marks[-1] = joined
                    continue
            marks.append(mark)
            previous = (letter.span, share, point.x) if share is not None else None
        return marks

    def _picture(self) -> Any:
        from PIL import Image

        rect = self.page.rect
        zoom = min(1.0, 1600 / max(rect.width, rect.height, 1))
        pixmap = self.page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False, colorspace=fitz.csRGB)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples), zoom

    def _check_removal(self, before: list[tuple[Any, ...]], picture: Any, removed: list[Letter]) -> None:
        """Stop when something other than the chosen letters changed."""
        from PIL import ImageChops, ImageDraw

        places = _Places()
        for letter in removed:
            places.add(letter.origin, letter)
        lost = [entry for entry in _difference(before, _painted(self.page)) if not places.near(entry[1:3])]
        if lost:
            text = "".join(entry[0] for entry in lost)[:40]
            raise RuntimeError(f"Se detuvo la exportación: al cambiar un texto de la página {page_number(self.page)} se perdería otro que no se tocó («{text}»). El original no cambió.")
        left = [letter for letter in _read_letters(self.page) if letter.text.strip() and any(found.text == letter.text for *_, found in places.near(letter.origin, 0.1))]
        if left:
            raise RuntimeError(f"Se detuvo la exportación: no se pudo quitar todo el texto original de la página {page_number(self.page)}. El original no cambió.")
        image, zoom = picture
        after, _ = self._picture()
        changes = ImageChops.difference(image, after).convert("L")
        draw = ImageDraw.Draw(changes)
        for letter in removed:
            margin = letter.height * 0.35 + 1
            box = ((letter.box + (-margin, -margin * 0.5, margin, margin * 0.5)) * self.page.rotation_matrix).normalize() * fitz.Matrix(zoom, zoom)
            draw.rectangle((box.x0, box.y0, box.x1, box.y1), fill=0)
        if sum(changes.histogram()[72:]) > 6:
            raise RuntimeError(f"Se detuvo la exportación: al quitar un texto de la página {page_number(self.page)} cambiaría otra parte de la página que no se tocó. El original no cambió.")

    # -- Describing the original ----------------------------------------------------------------

    def _describe(self, letters: list[Letter], chosen: set[int]) -> list[Look]:
        if not chosen:
            return []
        painted = _Places()
        for span in self.page.get_texttrace():
            for item in span["chars"]:
                painted.add(item[2], span)
        skews = self._skews({letters[index].origin for index in chosen})
        spans: dict[int, list[Letter]] = {}
        for index in sorted(chosen):
            spans.setdefault(letters[index].span, []).append(letters[index])
        looks = []
        for group in spans.values():
            first = next((letter for letter in group if letter.text.strip()), group[0])
            stretch = first.height / first.size if first.size else 1.0
            look = Look(group[0].origin, first.size, first.font, first.color, end=group[-1].box.x1, stretch=stretch if abs(stretch - 1) > 0.01 else 1.0)
            # `size` is the mean of both scales, so each one can be recovered from the other.
            look.scale = 1 / look.stretch ** 2
            look.skew = skews.get(first.origin, 0.0)
            # Several copies of a text can share a place, each one with its own paint.
            copies = [span for *_, span in painted.near(first.origin, 0.1)]
            spans_here = [span for span in copies if plain_font_name(span["font"]) == plain_font_name(first.font) and _color_number(span["color"]) == first.color]
            spans_here += [span for span in copies if span["type"] == 1 and span not in spans_here and plain_font_name(span["font"]) == plain_font_name(first.font)]
            for span in spans_here:
                look.opacity = min(look.opacity, float(span.get("opacity", 1)))
                if span["type"] == 1:
                    look.stroke = tuple(span["color"] or (0, 0, 0))
                    look.line_width = float(span.get("linewidth") or 1)
                    look.fill = any(other["type"] == 0 for other in spans_here)
                elif span["type"] == 3:
                    look.hidden = True
            self._measure_spacing(group, look)
            looks.append(look)
        return looks

    def _skews(self, origins: set[tuple[float, float]]) -> dict[tuple[float, float], float]:
        """Slant of letters that are upright fonts leaned by the document."""
        wanted = {(round(x * 10), round(y * 10)): (x, y) for x, y in origins}
        result: dict[tuple[float, float], float] = {}
        first, last = min(y for _, y in origins) - 1, max(y for _, y in origins) + 1
        try:
            # The blocks point into the text page without keeping it alive, so it needs a name of its own:
            # iterating over a temporary one reads freed memory and can crash the process.
            text_page = self.page.get_textpage(flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES).this
            for block in text_page:
                if block.m_internal.type != 0:
                    continue
                for line in block:
                    if line.m_internal.bbox.y1 < first or line.m_internal.bbox.y0 > last:
                        continue
                    for letter in line:
                        data = letter.m_internal
                        key = (round(data.origin.x * 10), round(data.origin.y * 10))
                        height = data.quad.ll.y - data.quad.ul.y
                        if key in wanted and height > 0:
                            skew = (data.quad.ul.x - data.quad.ll.x) / height
                            if abs(skew) > 0.02:
                                result[wanted[key]] = skew
        except AttributeError:  # pragma: no cover - older PyMuPDF
            pass
        return result

    def _measure_spacing(self, group: list[Letter], look: Look) -> None:
        """Find the space added between letters and words. Kerning is irregular and is not mistaken for it."""
        faces = self._original_faces(None, look.font)
        steps = []
        for left, right in zip(group, group[1:]):
            entry = next((found for face in faces if (found := face.find(left.text))), None)
            if entry and entry[1] > 0 and left.size:
                steps.append((left.text, (right.origin[0] - left.origin[0]) / left.size, entry[1]))
        letters = [(step, width) for text, step, width in steps if text.strip()]
        if look.stretch != 1 and letters:
            # Some fonts declare a wrong height. The widths tell whether the text is really scaled.
            ratio = sorted(step / width for step, width in letters)[len(letters) // 2]
            if abs(ratio - 1) < abs(ratio - 1 / look.stretch):
                look.stretch = look.scale = 1.0
        factor = look.stretch * look.scale

        def common(gaps: list[float], least: int) -> float:
            if len(gaps) < least:
                return 0.0
            middle = sorted(gaps)[len(gaps) // 2]
            regular = sum(abs(gap - middle) < 0.02 for gap in gaps) >= 0.6 * len(gaps)
            return middle if regular and abs(middle) > 0.01 else 0.0

        look.tracking = common([step - width * factor for step, width in letters], 2)
        look.word_gap = common([step - width * factor - look.tracking for text, step, width in steps if text.isspace()], 1)

    def _look_for(self, looks: list[Look], run: dict[str, Any]) -> Look:
        origin = run.get("origin")
        if origin:
            near = [look for look in looks if math.dist(look.origin, origin) < 1]
            if near:
                return max(near, key=lambda look: (look.font == run.get("font"), look.color == int(run.get("color") or 0) & 0xFFFFFF, -math.dist(look.origin, origin)))
        matching = [look for look in looks if look.font == run.get("font") and abs(look.size - float(run.get("size") or 11)) < 0.1]
        return (matching or looks or [Look((0, 0), 11, "", 0)])[0]

    # -- Fonts ----------------------------------------------------------------------------------

    def _original_faces(self, xref: Any, name: str) -> list[Face]:
        """The font of a text, followed by other subsets of the same font on the page."""
        key = plain_font_name(name)
        same = [other for other, other_name in self.font_names.items() if other_name == key]
        order = ([int(xref)] if xref and int(xref) in self.fonts else []) + [other for other in same if other != xref]
        return [face for face in (self._face(other) for other in order) if face.codes]

    def _face(self, xref: int) -> Face:
        cache_key = (id(self.source), xref)
        if cache_key not in self.cache:
            try:
                self.cache[cache_key] = (probe_font(self._scratch(), self._scratch_xref(xref)), {})
            except Exception:  # noqa: BLE001 - a damaged font counts as a font without letters
                self.cache[cache_key] = ({}, {})
        return Face(self.font_names.get(xref, ""), self.fonts[xref], self.cache[cache_key][0])

    def _scratch(self) -> fitz.Document:
        if self.scratch is None:
            self.scratch = fitz.open()
            self.scratch.insert_pdf(self.source, from_page=self.source_index, to_page=self.source_index, links=False, annots=False, widgets=False)
        return self.scratch

    def _scratch_xref(self, xref: int) -> int:
        key = next(entry[2] for entry in font_catalog(self.source[self.source_index]) if entry[0] == xref)
        return next(entry[0] for entry in font_catalog(self._scratch()[0]) if entry[2] == key)

    def _drawable(self, face: Face, character: str) -> tuple[bytes, float] | None:
        """Code of a character, if the font really draws something for it."""
        entry = face.find(character)
        if entry is None or character.isspace():
            return entry
        source_xref = next(xref for xref, copy in self.fonts.items() if copy == face.xref)
        checked = self.cache[(id(self.source), source_xref)][1]
        if entry[0] not in checked:
            blank = blank_codes(self._scratch(), self._scratch_xref(source_xref), [entry[0]])
            checked[entry[0]] = entry[0] not in blank
        return entry if checked[entry[0]] else None

    def _substitutes(self, missing: dict[tuple[str, int], set[str]]) -> dict[tuple[str, int], list[Face]]:
        """One face per stand-in font with the letters each original font lacks."""
        plan: dict[Any, tuple[fitz.Font, str, set[str]]] = {}
        users: dict[tuple[str, int], list[Any]] = {}
        for (name, flags), characters in missing.items():
            bold, italic, serif, mono = bool(flags & 16), bool(flags & 2), bool(flags & 4), bool(flags & 8)
            left = set(characters)
            for option in [("standard", name), *substitute_paths(name, bold, italic, serif, mono), ("cjk", "")]:
                if not left:
                    break
                if option not in plan:
                    font = standard_font(name) if option == ("standard", name) else fitz.Font("cjk") if option == ("cjk", "") else fitz.Font(fontfile=str(option))
                    if font is None:
                        continue
                    label = name.split("+", 1)[-1] if option == ("standard", name) else font.name
                    plan[option] = (font, label, set())
                covered = {character for character in left if plan[option][0].has_glyph(ord(character))}
                if covered:
                    plan[option][2].update(covered)
                    users.setdefault((name, flags), []).append(option)
                    left -= covered
            if left:
                raise ValueError(f"La fuente alternativa tampoco contiene estos caracteres: {''.join(sorted(left))}")
        faces = {}
        for option, (font, label, characters) in plan.items():
            if characters:
                data = subset_font(font.buffer, "".join(sorted(characters)))
                font = fitz.Font(fontbuffer=data)
                alias = f"EvS{zlib.crc32(data):08x}"
                xref = self.page.insert_font(fontname=alias, fontbuffer=data)
                codes = {character: (font.has_glyph(ord(character)).to_bytes(2, "big"), font.glyph_advance(ord(character))) for character in characters | {" "} if font.has_glyph(ord(character))}
                faces[option] = Face(label, xref, codes, alias)
        return {key: [faces[option] for option in options] for key, options in users.items()}

    def _glyphs(self, item: dict[str, Any], runs: list[dict[str, Any]], looks: list[Look], rises: list[float], scanned: bool) -> list[Glyph]:
        """Turn the runs into drawable letters and report every letter that needs another font."""
        prepared: list[tuple[dict[str, Any], Look, float, list[Face], list[tuple[str, Face | None, tuple[bytes, float] | None]]]] = []
        missing: dict[tuple[str, int], set[str]] = {}
        unavailable: set[tuple[str, int]] = set()
        not_embedded: set[tuple[str, int]] = set()
        for run, rise in zip(runs, rises):
            text = unicodedata.normalize("NFC", str(run.get("text", ""))).replace("\t", " ").replace("\r", "")
            if not text:
                continue
            look = self._look_for(looks, run)
            name, flags = str(run.get("font") or ""), int(run.get("flags") or 0)
            # The layer that OCR adds has no letters to reuse.
            faces = self._original_faces(run["font_xref"], name) if run.get("font_xref") and not (scanned and standard_font(name) is None) else []
            entries: list[tuple[str, Face | None, tuple[bytes, float] | None]] = []

            def lookup(piece: str) -> tuple[Face, tuple[bytes, float]] | None:
                return next(((face, entry) for face in faces if (entry := self._drawable(face, piece))), None)

            position = 0
            while position < len(text):
                character = text[position]
                expansion = LIGATURES.get(character)
                if expansion and all(lookup(letter) for letter in expansion):
                    # Separate letters can be found and copied; the joined one often cannot.
                    text = text[:position] + expansion + text[position + 1:]
                    character = text[position]
                elif expansion and not lookup(character):
                    text = text[:position] + expansion + text[position + 1:]
                    character = text[position]
                found = lookup(character)
                length = 1
                if found is None and not character.isspace():
                    # Some fonts only have the joined form of letters such as "fi".
                    for length in (3, 2):
                        piece = text[position:position + length]
                        joined = next((ligature for ligature, letters in LIGATURES.items() if letters == piece), piece)
                        found = (lookup(piece) or lookup(joined)) if len(piece) == length else None
                        if found:
                            break
                    else:
                        length = 1
                if found:
                    entries.append((text[position:position + length], *found))
                else:
                    entries.append((character, None, None))
                    if not character.isspace():
                        missing.setdefault((name, flags), set()).add(character)
                        if not faces:
                            unavailable.add((name, flags))
                        if run.get("font_xref") and self.source is not None and not self.source.extract_font(int(run["font_xref"]))[3]:
                            not_embedded.add((name, flags))
                position += length
            prepared.append((run, look, rise, faces, entries))

        if missing and not self.allow_substitutes:
            for (name, flags), characters in missing.items():
                standard = standard_font(name) if (name, flags) in not_embedded else None
                if standard is None or not all(standard.has_glyph(ord(character)) for character in characters):
                    detail = "la fuente no está incrustada o no es compatible" if (name, flags) in unavailable else f"caracteres no disponibles: {''.join(sorted(characters))}"
                    raise ValueError(f"No se puede usar la fuente original {name}: {detail}. Activa 'Permitir fuente alternativa' para exportar.")
        substitutes = self._substitutes(missing) if missing else {}
        for key, characters in missing.items():
            name = key[0].split("+", 1)[-1] or "desconocida"
            replacement = ", ".join(dict.fromkeys(face.label for face in substitutes[key]))
            if key in unavailable:
                if standard_font(key[0]) is None:
                    self._warn(item, "font_substituted", f"No se puede reutilizar la fuente «{name}». El texto se escribió con «{replacement}».", font=name, replacement=replacement)
            else:
                letters = "".join(sorted(characters))
                self._warn(item, "letters_substituted", f"La fuente «{name}» no tiene {'la letra' if len(letters) == 1 else 'las letras'} «{letters}». Se {'escribió' if len(letters) == 1 else 'escribieron'} con «{replacement}».",
                           font=name, replacement=replacement, characters=letters)

        glyphs: list[Glyph] = []
        previous: Look | None = None
        for run, look, rise, faces, entries in prepared:
            gap = self._gap(previous, look, run)
            if gap and glyphs:
                glyphs.append(Glyph(" " if gap > 0.15 else "\u200a", None, gap / (look.stretch * look.scale) - look.tracking, glyphs[-1].face, look, look.size, look.color, 0.0))
            previous = look
            size, color = max(1.0, float(run.get("size") or 11)), int(run.get("color") or 0) & 0xFFFFFF
            if look.size:
                rise *= size / look.size
            stand_ins = substitutes.get((str(run.get("font") or ""), int(run.get("flags") or 0)), [])
            for character, face, entry in entries:
                if entry is None:
                    options = stand_ins if not character.isspace() else [*faces, *stand_ins]
                    face = next((option for option in options if option.find(character)), None)
                    entry = face.find(character) if face else None
                if entry is None or character == "\n":
                    glyphs.append(Glyph(character, None, 0.0 if character == "\n" else 0.25, face or next(iter([*faces, *stand_ins]), Face("")), look, size, color, rise))
                else:
                    glyphs.append(Glyph(character, entry[0], entry[1], face, look, size, color, rise))
        return glyphs

    @staticmethod
    def _gap(previous: Look | None, look: Look, run: dict[str, Any]) -> float:
        """Distance that the document left between two fragments of a line, relative to the size."""
        origin = run.get("origin")
        if previous is None or previous is look or not origin or not look.size or math.dist(look.origin, origin) >= 1:
            return 0.0
        gap = (look.origin[0] - previous.end) / look.size
        same_line = abs(look.origin[1] - previous.origin[1]) < 0.5 * max(look.size, previous.size)
        return gap if same_line and 0.02 < abs(gap) and -0.3 < gap < 3 else 0.0

    def _warn(self, item: dict[str, Any], code: str, message: str, **details: Any) -> None:
        self.warnings.append(make_warning(page_number(self.page), item.get("id"), code, message, **details))

    # -- Writing --------------------------------------------------------------------------------

    def original_alignment(self, item: dict[str, Any]) -> str:
        """Alignment of the text in the document, from the edit itself or from the page that it comes from."""
        from .pdf_text_layout import describe_text

        payload = item.get("payload") or {}
        if payload.get("original_align"):
            return str(payload["original_align"])
        if self.source is None or not payload.get("original_bounds"):
            return "left"
        key = (id(self.source), "alignments", self.source_index)
        if key not in self.cache:
            self.cache[key] = [(_bounds_rect(block["bounds"]), block["alignment"]) for block in describe_text(self.source[self.source_index], {})]
        start = _bounds_rect(payload["original_bounds"][0]).tl
        return next((alignment for box, alignment in self.cache[key] if abs(box.tl - start) < 0.75), "left")

    def write(self, item: dict[str, Any], rect: fitz.Rect, runs: list[dict[str, Any]], *, opacity: float, alignment: str | None, scanned: bool = False) -> None:
        """Write the new text, once for each copy that made up the original one. Without an alignment, it keeps its own."""
        self.pending.pop(id(item), None)
        first_warning = len(self.warnings)
        alignment = alignment or self.original_alignment(item)
        for shift, layer in self._layers(item, runs) if not scanned else [((0.0, 0.0), runs)]:
            self._write_layer(item, rect + (*shift, *shift), layer, opacity=opacity, alignment=alignment, scanned=scanned)
        unique = {entry["code"] + entry["message"]: entry for entry in self.warnings[first_warning:]}
        self.warnings[first_warning:] = unique.values()

    def _layers(self, item: dict[str, Any], runs: list[dict[str, Any]]) -> list[tuple[tuple[float, float], list[dict[str, Any]]]]:
        """Titles with a shadow, an outline or fake bold are several copies of a text, one over another.

        Someone who edits one of them expects all of them to change.
        """
        plain = [((0.0, 0.0), runs)]
        looks = self.looks.get(id(item)) or []
        origins = [run["origin"] for run in (item.get("payload") or {}).get("original_runs") or [] if run.get("origin")]
        if id(item) in self.shared or not origins or len(looks) <= len(origins):
            return plain
        stacks: dict[tuple[float, float], list[Look]] = {}
        for origin in origins:
            stacks[tuple(origin)] = [look for look in looks if math.dist(look.origin, origin) <= max(0.5, look.size * 0.12)]
        depth = len(stacks[tuple(origins[0])])
        if depth < 2 or len(stacks) != len(origins) or any(len(stack) != depth for stack in stacks.values()) or any(tuple(run.get("origin") or ()) not in stacks for run in runs):
            return plain
        sources = {copy: xref for xref, copy in self.fonts.items()}
        layers = []
        for level in range(depth):
            layer = []
            for run in runs:
                stack = stacks[tuple(run["origin"])]
                edited = max(range(depth), key=lambda index: (plain_font_name(stack[index].font) == plain_font_name(str(run.get("font") or "")), stack[index].color == run.get("color")))
                look = stack[level]
                if level == edited:
                    layer.append(run)
                    continue
                type3 = re.fullmatch(r"Type3 \((\d+) 0 R\)", look.font)
                xref = sources.get(int(type3[1])) if type3 else next((value for value, name in self.font_names.items() if name == plain_font_name(look.font)), None)
                size = float(run.get("size") or look.size) * look.size / stack[edited].size
                layer.append({**run, "font": look.font, "font_xref": xref, "color": look.color, "size": size, "origin": list(look.origin)})
            look = stacks[tuple(runs[0]["origin"])][level]
            shift = (look.origin[0] - runs[0]["origin"][0], look.origin[1] - runs[0]["origin"][1])
            layers.append((shift, layer))
        return layers

    def _write_layer(self, item: dict[str, Any], rect: fitz.Rect, runs: list[dict[str, Any]], *, opacity: float, alignment: str, scanned: bool) -> None:
        """Write a text on the original baselines, moved with the box."""
        payload = item.get("payload") or {}
        looks = self.looks.get(id(item)) or []
        original_lines = _line_positions(payload.get("original_runs"))
        rises = []
        for run in runs:
            origin = run.get("origin")
            line = min(original_lines, key=lambda value: abs(value - origin[1]), default=None) if origin and original_lines else None
            rise = line - origin[1] if line is not None and origin else 0.0
            # Superscripts and subscripts keep their distance to the line.
            rises.append(rise if abs(rise) > 0.05 * float(run.get("size") or 11) else 0.0)
        if scanned:
            looks = [Look(look.origin, look.size, look.font, look.color, look.end, look.stretch, look.scale) for look in looks]
        glyphs = self._glyphs(item, runs, looks, rises, scanned)
        sizes = [glyph.size * glyph.look.stretch for glyph in glyphs if glyph.text.strip()]
        if not sizes:
            return
        largest = max(sizes)
        reference = original_lines or sorted({look.origin[1] for look in looks})[:1]
        top = min((bounds["y"] for bounds in payload.get("original_bounds") or []), default=rect.y0)
        boxes = [_bounds_rect(bounds) for bounds in payload.get("original_bounds") or []]
        original_width = max(box.x1 for box in boxes) - min(box.x0 for box in boxes) if boxes else rect.width
        baselines = [value + rect.y0 - top for value in reference] or [rect.y0 + largest * 0.95]
        # Text that was made larger or smaller keeps the same proportion between lines.
        before_size = max((float(run.get("size") or 11) for run in payload.get("original_runs") or [] if str(run.get("text", "")).strip()), default=0.0)
        after_size = max(float(run.get("size") or 11) for run in runs if str(run.get("text", "")).strip())
        resized = after_size / before_size if before_size else 1.0
        baselines = [baselines[0] + (value - baselines[0]) * resized for value in baselines]
        pitch = (baselines[-1] - baselines[0]) / (len(baselines) - 1) if len(baselines) > 1 else largest * 1.2
        if len(baselines) == 1:
            self._keep_word_spacing(glyphs, original_width)
        extents = self._line_extents(item, original_lines, rect.x0 - min((box.x0 for box in boxes), default=rect.x0))
        # Text that was centred or on the right grows around the same point. A box that was made wider or
        # narrower on purpose is respected instead; that of a single line comes with the free space at its right.
        grown = rect.width - original_width
        anchored = (alignment in {"center", "right"} and bool(extents) and self.original_alignment(item) == alignment
                    and grown > -1 and (len(baselines) == 1 or grown <= original_width * 0.03 + 1))
        indents = [0.0]
        if alignment in {"left", "justify"} and len(extents) > 1 and self.original_alignment(item) in {"left", "justify"}:
            # The indent of the first line, or of the lines after a bullet.
            indents = [start - min(extents)[0] for start, _ in extents]
            if max(indents) < 0.5 or max(indents) > rect.width / 2:
                indents = [0.0]
            else:
                self._keep_marker_gap(item, glyphs)

        def indent(number: int) -> float:
            return indents[min(number, len(indents) - 1)]

        def positions(count: int, scale: float) -> list[float]:
            # Smaller text keeps the first baseline and brings its lines closer together.
            result = [baselines[0] + (value - baselines[0]) * scale for value in baselines[:count]]
            while len(result) < count:
                result.append(result[-1] + pitch * scale)
            return result

        free: list[tuple[float, float, float]] = []

        def free_space() -> tuple[float, float, float]:
            if not free:
                area = fitz.Rect(rect.x0, rect.y0, rect.x0 + min(original_width, rect.width), rect.y1)
                free.append(self._free_space(area, baselines[0], positions(max(1, len(baselines)), 1.0)[-1], largest))
            return free[0]

        def attempt(width: float, bottom: float, scale: float) -> list[list[Glyph]] | None:
            lines = _break_lines(glyphs, width, scale, indent)
            slack = max(1.0, width * 0.004)
            if len(lines) > max(1, len(original_lines)):
                # Lines that were not there before must not cover what is below.
                bottom = min(bottom, free_space()[2])
            if any(_width(line, scale) > width - indent(number) + slack for number, line in enumerate(lines)) or positions(len(lines), scale)[-1] > bottom + 0.5:
                return None
            return lines

        scale = 1.0
        left, width = rect.x0, rect.width
        single = len(baselines) == 1 and alignment in {"left", "justify"}
        if single and _width(glyphs, 1.0) > original_width + 1:
            # The box may reach over a cell border or another text that the longer line would cross.
            width = min(width, max(original_width, free_space()[1] - left))
        if anchored:
            start, right, _ = free_space()
            axis = (min(extents)[0] + max(end for _, end in extents)) / 2 if alignment == "center" else max(end for _, end in extents)
            room = max(original_width, 2 * min(axis - start, right - axis) if alignment == "center" else axis - start)

        def placed(width: float) -> float:
            return axis - (width / 2 if alignment == "center" else width)

        def first_attempt() -> tuple[list[list[Glyph]] | None, float, float]:
            if not anchored:
                return attempt(width, rect.y1, scale), left, width
            # The free space of both sides is used before adding lines.
            options = [(attempt(value, rect.y1, scale), placed(value), value) for value in (original_width, room)]
            kept = [option for option in options if option[0] is not None and len(option[0]) <= len(original_lines)]
            return next(iter(kept or [option for option in reversed(options) if option[0] is not None]), options[0])

        lines, left, width = first_attempt()
        if any(glyph.extra for glyph in glyphs) and (lines is None or len(lines) > 1):
            for glyph in glyphs:
                glyph.extra = min(0.0, glyph.extra)
            lines, left, width = first_attempt()
        if lines is None:
            start, right, bottom = free_space()
            wide = max(rect.x0 + width, right) - rect.x0 if single else width
            forced = any(glyph.text == "\n" for glyph in glyphs)

            def options(scale: float) -> list[tuple[float, float, float]]:
                if anchored:
                    return [(placed(room), room, rect.y1), (placed(room), room, max(rect.y1, bottom))]
                # To the right, then to the left, which keeps the right edge, and then downwards.
                result = [(rect.x0, wide, rect.y1)]
                needed = _width(glyphs, scale)
                if single and not forced and needed <= right - start:
                    result.append((max(rect.x0 + original_width, start + needed) - needed, needed, rect.y1))
                return result + [(rect.x0, item_width, max(rect.y1, bottom)) for item_width in dict.fromkeys((width, wide))]

            while lines is None and scale >= MINIMUM_SCALE and largest * scale >= min(MINIMUM_SIZE, largest):
                for left, room, limit in options(scale):
                    lines = attempt(room, limit, scale)
                    if lines is not None:
                        width = room
                        break
                else:
                    scale = round(scale - 0.02, 2)
            if lines is not None and scale == 1:
                self._warn(item, "text_expanded", "El texto nuevo no cabía en su sitio y ocupa parte del espacio libre que tenía al lado o debajo.", lines=len(lines))
            if lines is None:
                raise ValueError("El texto editado no cabe en el párrafo. Reduce el texto o amplía su cuadro.")
            if scale < 1:
                self._warn(item, "text_shrunk", f"El texto nuevo no cabía ni usando el espacio libre. Su tamaño bajó de {largest:.1f} a {largest * scale:.1f} puntos.",
                           original_size=round(largest, 2), size=round(largest * scale, 2))
        elif original_lines and len(lines) > len(original_lines):
            self._warn(item, "text_expanded", f"El texto nuevo ocupa {len(lines)} líneas y antes ocupaba {len(original_lines)}.", lines=len(lines))

        margins = [indent(number) for number in range(len(lines))]
        self._remember_place(item, lines, positions(len(lines), scale), left, width, margins, alignment, scale, resized, largest)
        before = _painted(self.page)
        picture = self.picture or self._picture()[0]
        content = self._content(lines, positions(len(lines), scale), left, width, margins, alignment, scale, opacity)
        if not self.page.is_wrapped:
            self.page.wrap_contents()
        fitz.TOOLS._insert_contents(self.page, content.encode("ascii"), 1)
        after = _painted(self.page)
        if _difference(before, after):
            raise RuntimeError(f"Se detuvo la exportación: al escribir un texto en la página {page_number(self.page)} cambiaría otro que no se tocó. El original no cambió.")
        self.picture = self._picture()[0]
        if picture.tobytes() == self.picture.tobytes() and any(not glyph.look.hidden and glyph.look.opacity * opacity > 0 for glyph in glyphs):
            self._warn(item, "text_not_visible", "El texto nuevo no se distingue en la página. Puede tener el mismo color que el fondo.")
        written = Counter(entry[0] for entry in after) - Counter(entry[0] for entry in before)
        expected = Counter(character for glyph in glyphs for character in glyph.text if not character.isspace())
        if set(expected) - set(written) - set(LIGATURES):
            unreadable = "".join(sorted(set(expected) - set(written)))
            self._warn(item, "text_not_searchable", f"El texto se ve bien, pero al buscar o copiar pueden fallar estos caracteres: «{unreadable}».", characters=unreadable)

    def _remember_place(self, item: dict[str, Any], lines: list[list[Glyph]], baselines: list[float], left: float, width: float, margins: list[float], alignment: str, scale: float, resized: float, size: float) -> None:
        """Area of the written text, with the same room above and below its lines as the original one."""
        payload = item.get("payload") or {}
        boxes = [_bounds_rect(bounds) for bounds in payload.get("original_bounds") or []]
        original = _line_positions(payload.get("original_runs"))
        above, below = size * 0.95, size * 0.25
        if boxes and original:
            above, below = ((original[0] - min(box.y0 for box in boxes)) * resized * scale, (max(box.y1 for box in boxes) - original[-1]) * resized * scale)
        widths = [_width(line, scale) for line in lines]
        full = alignment == "justify" and len(lines) > 1
        starts = [left + ((width - value) if alignment == "right" else (width - value) / 2 if alignment == "center" else margin) for value, margin in zip(widths, margins)]
        area = fitz.Rect(min(starts), baselines[0] - above, left + width if full else max(start + value for start, value in zip(starts, widths)), baselines[-1] + below)
        if id(item) in self.placed:
            area |= self.placed[id(item)][0]  # The other copies of a text with a shadow.
        self.placed[id(item)] = area, round(size * scale, 2)

    def _line_extents(self, item: dict[str, Any], baselines: list[float], shift: float) -> list[tuple[float, float]]:
        """Where the visible letters of each original line start and end, moved with the box."""
        lines: dict[float, list[Letter]] = {}
        for letter in self.originals.get(id(item), []) if baselines else []:
            lines.setdefault(min(baselines, key=lambda value: abs(value - letter.origin[1])), []).append(letter)
        return [(min(letter.area[0] for letter in lines[key]) + shift, max(letter.area[2] for letter in lines[key]) + shift) for key in sorted(lines)]

    def _keep_marker_gap(self, item: dict[str, Any], glyphs: list[Glyph]) -> None:
        """The text after a bullet or a number starts where it did, in line with the lines below."""
        from .pdf_text_layout import marker_length

        originals = self.originals[id(item)]
        length = marker_length("".join(glyph.text for glyph in glyphs[:24]))
        visible = "".join(glyph.text for glyph in glyphs[:length]).strip()
        count = len(visible)
        gaps = [glyph for glyph in glyphs[:length] if glyph.text.isspace()]
        if not gaps or len(originals) <= count or "".join(letter.text for letter in originals[:count]) != visible:
            return
        gap = gaps[-1]
        width = originals[count].origin[0] - originals[0].origin[0] - sum(_advance(glyph, 1.0) for glyph in glyphs[:length] if glyph is not gap)
        if width > 0:
            # Another kind of space, so that justifying the line does not make it wider.
            gap.text, gap.code, gap.extra = "\u2002", None, 0.0
            gap.advance = (width / gap.size - gap.look.tracking) / (gap.look.stretch * gap.look.scale)

    @staticmethod
    def _keep_word_spacing(glyphs: list[Glyph], width: float) -> None:
        """A line of a justified paragraph keeps its wide spaces and, if they allow it, its right edge."""
        spaces = [glyph for glyph in glyphs if glyph.text == " " and glyph.code is not None]
        for glyph in spaces:
            glyph.extra = glyph.look.word_gap
        if spaces and any(glyph.extra for glyph in spaces):
            share = (width - _width(glyphs, 1.0)) / sum(glyph.size for glyph in spaces)
            if all(-0.05 <= glyph.extra + share <= 0.6 for glyph in spaces):
                for glyph in spaces:
                    glyph.extra += share

    def _free_space(self, rect: fitz.Rect, first: float, last: float, size: float) -> tuple[float, float, float]:
        """Left, right and bottom limits that a text can grow to without reaching anything else."""
        page = self.page
        left = min(24.0, max(0.0, rect.x0))
        right, bottom = page.cropbox.width - min(24.0, max(0.0, rect.x0)), page.cropbox.height - 18
        top, low = first - size * 0.75, last + size * 0.25
        solid = [fitz.Rect(letter.box.x0, letter.origin[1] - letter.height * 0.75, letter.box.x1, letter.origin[1] + letter.height * 0.25) if letter.upright else letter.box
                 for letter in _read_letters(page) if letter.text.strip()]
        # Other edited texts are not on the page yet, but their place is taken.
        solid += [area for areas in self.pending.values() for area in areas]
        frames = [fitz.Rect(info["bbox"]) for info in page.get_image_info()]
        for drawing in page.get_drawings():
            for shape in drawing["items"]:
                if shape[0] == "l":
                    solid.append(fitz.Rect(min(shape[1].x, shape[2].x), min(shape[1].y, shape[2].y), max(shape[1].x, shape[2].x) + 0.1, max(shape[1].y, shape[2].y) + 0.1))
                elif shape[0] == "re":
                    frames.append(fitz.Rect(shape[1]))
                else:
                    frames.append(fitz.Rect(drawing["rect"]))
                    break
        text = fitz.Rect(rect.x0, top, rect.x1, low)
        for frame in frames:
            # Text inside a frame, a cell or a coloured background stays inside it.
            if frame.x0 <= text.x0 + 1 and frame.y0 <= top + size * 0.5 and frame.y1 >= low - size * 0.5 and frame.x1 > text.x0 + size:
                # The border of a whole page needs more room than that of a cell.
                margin = max(2.0, min(size * 0.5, frame.width * 0.02))
                left, right, bottom = max(left, frame.x0 + margin), min(right, frame.x1 - margin), min(bottom, frame.y1 - size * 0.1)
            else:
                solid.append(frame)
        for box in solid:
            # Lines that are close together overlap a little without being side by side.
            if min(box.y1, low) - max(box.y0, top) <= 0.3 * min(size, box.height):
                continue
            if box.x0 >= rect.x1 - 1:
                right = min(right, box.x0 - (4 if box.width > 1 else 2))
            if box.x1 <= rect.x0 + 1:
                left = max(left, box.x1 + (4 if box.width > 1 else 2))
        left, right = min(left, rect.x0), max(right, rect.x1)
        for box in solid:
            if box.x0 < right and box.x1 > rect.x0 and box.y0 >= low - size * 0.2:
                bottom = min(bottom, box.y0 - 1)
        return left, right, bottom - size * 0.25

    def _content(self, lines: list[list[Glyph]], baselines: list[float], left: float, width: float, margins: list[float], alignment: str, scale: float, opacity: float) -> str:
        to_page = _to_content(self.page)
        output = ["q"]
        for number, (line, baseline, margin) in enumerate(zip(lines, baselines, margins)):
            while line and line[-1].text.isspace():
                line = line[:-1]
            spare = width - margin - _width(line, scale)
            gaps = sum(glyph.text == " " for glyph in line)
            closed = number == len(lines) - 1 or lines[number][-1:] and lines[number][-1].text == "\n"
            # A full line can exceed the width by a hair, and then its spaces shrink.
            stretch = spare / gaps if alignment == "justify" and gaps and not closed else 0.0
            x = left + margin + (spare if alignment == "right" else spare / 2 if alignment == "center" else 0.0)
            index = 0
            while index < len(line):
                # Consecutive letters with the same look go in a single text object.
                head = line[index]
                end = index
                while end < len(line) and _same_paint(line[end], head):
                    end += 1
                output.append(self._piece(line[index:end], fitz.Point(x, baseline - head.rise * scale), to_page, stretch, scale, opacity))
                x += sum(_advance(glyph, scale) for glyph in line[index:end]) + stretch * sum(glyph.text == " " for glyph in line[index:end])
                index = end
        output.append("Q")
        return "\n".join(output) + "\n"

    def _piece(self, glyphs: list[Glyph], point: fitz.Point, to_page: fitz.Matrix, stretch: float, scale: float, opacity: float) -> str:
        head = glyphs[0]
        look = head.look
        if not any(glyph.code is not None for glyph in glyphs):
            return ""
        height = head.size * look.stretch * scale
        horizontal = look.scale
        point = point * to_page
        fill = tuple((head.color >> shift & 255) / 255 for shift in (16, 8, 0))
        mode = 3 if look.hidden else 0 if look.stroke is None else 2 if look.fill else 1
        operators = [f"BT /{head.face.resource or self._resource('Font', f'EvF{head.face.xref}', f'{head.face.xref} 0 R')} {height:.4f} Tf {mode} Tr {horizontal * 100:.3f} Tz {head.size * look.tracking * scale / horizontal:.4f} Tc"]
        operators.append("{:.4f} {:.4f} {:.4f} rg".format(*fill))
        if look.stroke is not None:
            # A colour chosen by the person applies to the outline too.
            stroke = look.stroke if head.color == look.color and len(look.stroke) == 3 else fill
            operators.append("{:.4f} {:.4f} {:.4f} RG".format(*stroke) + f" {look.line_width * scale:.4f} w")
        alpha = look.opacity * opacity
        if alpha < 0.999:
            operators.append(f"/{self._resource('ExtGState', f'EvG{round(alpha * 1000)}', f'<</ca {alpha:.4f}/CA {alpha:.4f}>>')} gs")
        operators.append(f"1 0 {look.skew:.4f} 1 {point.x:.4f} {point.y:.4f} Tm")
        shown = ["["]
        for glyph in glyphs:
            if glyph.code is not None:
                shown.append(f"<{glyph.code.hex()}>")
            extra = (_advance(glyph, scale) if glyph.code is None else glyph.extra * glyph.size * scale) + (stretch if glyph.text == " " else 0.0)
            if extra:
                shown.append(f"{-extra * 1000 / (height * horizontal):.3f}")
        operators.append("".join(shown).replace("><", "") + "] TJ ET")
        return "q " + " ".join(operators) + " Q"

    def _resource(self, category: str, name: str, value: str) -> str:
        """Add an entry to the page resources, which may be shared or stored apart."""
        document = self.page.parent
        owner, path = self.page.xref, "Resources"
        kind, current = document.xref_get_key(owner, path)
        if kind == "xref":
            owner, path = int(current.split()[0]), ""
        elif kind == "null":
            document.xref_set_key(owner, path, "<<>>")
        path = f"{path}/{category}" if path else category
        kind, current = document.xref_get_key(owner, path)
        if kind == "xref":
            owner, path = int(current.split()[0]), ""
        elif kind == "null":
            document.xref_set_key(owner, path, "<<>>")
        target = f"{path}/{name}" if path else name
        if document.xref_get_key(owner, target)[0] == "null":
            document.xref_set_key(owner, target, value)
        return name


def _same_paint(left: Glyph, right: Glyph) -> bool:
    return left.face.xref == right.face.xref and left.look is right.look and left.size == right.size and left.color == right.color and left.rise == right.rise


def _line_positions(runs: Any) -> list[float]:
    from .pdf_editor_processor import _run_baselines

    return _run_baselines(runs)


def _advance(glyph: Glyph, scale: float) -> float:
    return glyph.size * scale * (glyph.advance * glyph.look.stretch * glyph.look.scale + (glyph.look.tracking + glyph.extra if glyph.text != "\n" else 0.0))


def _width(glyphs: list[Glyph], scale: float) -> float:
    end = len(glyphs)
    while end and glyphs[end - 1].text.isspace():
        end -= 1
    return sum(_advance(glyph, scale) for glyph in glyphs[:end])


def _breaks_after(glyph: Glyph, following: Glyph) -> bool:
    if following.text.isspace():
        return False
    if glyph.text == " ":
        return True
    if glyph.text in "-\u2010\u2013\u2014/" and following.text.isalpha():
        return True
    return any(unicodedata.east_asian_width(item.text[0]) in "WF" for item in (glyph, following)) and following.text not in "、。，．）」』！？"


def _break_lines(glyphs: list[Glyph], width: float, scale: float, indent: Callable[[int], float] = lambda number: 0.0) -> list[list[Glyph]]:
    limit = width + max(1.0, width * 0.004)
    lines: list[list[Glyph]] = []
    line: list[Glyph] = []
    used = 0.0
    last_break = 0
    for index, glyph in enumerate(glyphs):
        if glyph.text == "\n":
            lines.append([*line, glyph])
            line, used, last_break = [], 0.0, 0
            continue
        line.append(glyph)
        used += _advance(glyph, scale)
        if not glyph.text.isspace() and used > limit - indent(len(lines)) and last_break:
            lines.append(line[:last_break])
            line = line[last_break:]
            used = sum(_advance(item, scale) for item in line)
            last_break = 0
        if index + 1 < len(glyphs) and _breaks_after(glyph, glyphs[index + 1]):
            last_break = len(line)
    lines.append(line)
    return lines
