"""Reads the text of a page as paragraphs: which lines belong together and how they are aligned.

A PDF only stores letters and places, so everything here is deduced. When something is unsure the
simplest answer is given: lines stay apart and the alignment is "left".
"""

from __future__ import annotations

import bisect
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from .pdf_text_edit import ANNOTATION_REASON, DIRECTION_REASON, content_origins, is_upright


# The private characters are the bullets of Symbol and Wingdings.
_BULLET = r"[•·▪●○◦‣⁃■□➢➤✓✔\uf0b7\uf0a7\uf0d8\uf0fc\uf076]"
_BULLET_START = re.compile(_BULLET)
_NUMBERING = re.compile(r"(?:[-–—*]|\(?\d{1,3}[.)]|\d{1,3}(?:\.\d{1,3})+\.?|\(?[a-zA-Z][.)]|\(?[ivxlcdm]{2,6}[.)])\s")
_ONLY_MARKER = re.compile(rf"(?:{_BULLET}|[-–—*]|\(?\d{{1,3}}[.)]|\(?[a-zA-Z][.)])\s*")
_LEADING_MARKER = re.compile(rf"(?:{_BULLET}\s*|{_NUMBERING.pattern}\s*)(?=\S)")
_FIGURE = re.compile(r"[\s\d.,:/%()+\-−$€£°#]*\d[\s\d.,:/%()+\-−$€£°#]*")
_SAME = 0.75  # Points between two edges that count as the same.


def marker_length(text: str) -> int:
    """Characters of the bullet or number that starts a text, with the spaces after it."""
    match = _LEADING_MARKER.match(text)
    return match.end() if match else 0


@dataclass
class _Line:
    """What is read as one line, even if its superscripts are stored apart."""

    spans: list[dict[str, Any]]
    upright: bool
    direction: tuple[float, float]
    after_image: bool = False
    paragraph: int = -1
    text: str = field(init=False)
    main: dict[str, Any] = field(init=False)

    def __post_init__(self) -> None:
        # Fragments of spaces are left out before this, so a gap stands for them.
        pieces = [("" if index == 0 or span["bbox"][0] - self.spans[index - 1]["bbox"][2] < 0.15 * span["size"] else " ") + str(span["text"]) for index, span in enumerate(self.spans)]
        self.text = "".join(pieces).strip().replace("\u00a0", " ")
        letters: Counter[float] = Counter()
        for span in self.spans:
            letters[round(span["size"], 1)] += len(span["text"].strip())
        # Superscripts are smaller, but a formula can have more letters in them than in the line.
        size = max(letters, key=lambda value: (letters[value] * value ** 2, value))
        self.main = next(span for span in self.spans if round(span["size"], 1) == size)
        self.x0 = min(span["bbox"][0] for span in self.spans)
        self.y0 = min(span["bbox"][1] for span in self.spans)
        self.y1 = max(span["bbox"][3] for span in self.spans)
        last = max(self.spans, key=lambda span: span["bbox"][2])
        blanks = len(last["text"]) - len(last["text"].rstrip())
        # Spaces at the end are not seen, and the document did not count them when aligning the line.
        self.x1 = last["bbox"][2] - blanks * 0.26 * last["size"]

    @property
    def size(self) -> float:
        return float(self.main["size"])

    @property
    def baseline(self) -> float:
        return float(self.main["origin"][1])

    @property
    def center(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def bold(self) -> bool | None:
        """None when the line mixes both."""
        kinds = {bool(span.get("flags", 0) & 16) for span in self.spans}
        return kinds.pop() if len(kinds) == 1 else None


class _Rules:
    """Borders and backgrounds of the page that separate texts."""

    def __init__(self, page: fitz.Page) -> None:
        self.horizontal: list[tuple[float, float, float]] = []
        self.vertical: list[tuple[float, float, float]] = []
        self.backgrounds: list[fitz.Rect] = []
        for drawing in page.get_drawings():
            color = drawing.get("color") or drawing.get("fill")
            if color and min(color) > 0.92:
                continue
            for shape in drawing.get("items", []):
                if shape[0] == "l":
                    a, b = shape[1], shape[2]
                    if abs(a.y - b.y) <= 1 and abs(a.x - b.x) >= 8:
                        self.horizontal.append(((a.y + b.y) / 2, min(a.x, b.x), max(a.x, b.x)))
                    elif abs(a.x - b.x) <= 1 and abs(a.y - b.y) >= 8:
                        self.vertical.append(((a.x + b.x) / 2, min(a.y, b.y), max(a.y, b.y)))
                elif shape[0] == "re":
                    r = shape[1]
                    if r.width >= 8 and r.height <= 2:
                        self.horizontal.append(((r.y0 + r.y1) / 2, r.x0, r.x1))
                    elif r.width <= 2 and r.height >= 8:
                        self.vertical.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
                    elif r.width >= 8 and drawing.get("color") is not None:
                        self.horizontal.extend(((r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)))
                        if r.height >= 8:
                            self.vertical.extend(((r.x0, r.y0, r.y1), (r.x1, r.y0, r.y1)))
                    elif r.width >= 8 and r.height >= 8:
                        self.backgrounds.append(fitz.Rect(r))

    def crossing(self, x0: float, x1: float, y: float) -> list[float]:
        return sorted({x for x, top, bottom in self.vertical if x0 < x < x1 and top <= y <= bottom})

    def between(self, above: _Line, below: _Line, size: float) -> bool:
        """Whether a border separates two lines that are one over the other."""
        first = (above.y0 + above.y1) / 2 + size * 0.35
        last = (below.y0 + below.y1) / 2 - size * 0.35
        left, right = max(above.x0, below.x0), min(above.x1, below.x1)
        if any(first < y < last and min(right, x1) - max(left, x0) > 4 for y, x0, x1 in self.horizontal):
            return True
        # The colour behind some words is not a border, but that of a whole row or cell is.
        left, right = min(above.x0, below.x0) + 1, max(above.x1, below.x1) - 1
        return any(area.x0 <= left and area.x1 >= right and any(first < y < last for y in (area.y0, area.y1)) for area in self.backgrounds)

    def cell(self, line: _Line) -> tuple[float, float] | None:
        """Left and right borders of the cell or box that holds a line."""
        middle = (line.y0 + line.y1) / 2
        lefts = [x for x, top, bottom in self.vertical if top <= middle <= bottom and x <= line.x0 + 1]
        rights = [x for x, top, bottom in self.vertical if top <= middle <= bottom and x >= line.x1 - 1]
        for area in self.backgrounds:
            if area.y0 <= middle <= area.y1 and area.x0 <= line.x0 + 1 and area.x1 >= line.x1 - 1:
                lefts.append(area.x0)
                rights.append(area.x1)
        return (max(lefts), min(rights)) if lefts and rights else None


class _FontXrefs:
    """Finds the font object of a fragment. Names may carry a six-letter subset prefix."""

    def __init__(self, page: fitz.Page, cache: dict[int, fitz.Font | None]) -> None:
        self.document = page.parent
        self.cache = cache
        self.xrefs: dict[str, list[int]] = {}
        for resource in page.get_fonts(full=True):
            found = self.xrefs.setdefault(self._key(str(resource[3])), [])
            if int(resource[0]) not in found:
                found.append(int(resource[0]))

    @staticmethod
    def _key(name: str) -> str:
        name = name.split("+", 1)[-1]
        key = "".join(ch for ch in name.casefold() if ch.isalnum()).replace("regular", "")
        return key[:-2] if key.endswith("mt") else key

    def find(self, name: str, text: str) -> int | None:
        type3 = re.fullmatch(r"Type3 \((\d+) 0 R\)", name)
        if type3 and any(int(type3[1]) in xrefs for xrefs in self.xrefs.values()):
            return int(type3[1])
        candidates = self.xrefs.get(self._key(name), [])
        if len(candidates) < 2:
            return candidates[0] if candidates else None
        for xref in candidates:
            if xref not in self.cache:
                try:
                    data = self.document.extract_font(xref)[3]
                    self.cache[xref] = fitz.Font(fontbuffer=data) if data else None
                except Exception:  # noqa: BLE001 - a damaged font counts as a font without letters
                    self.cache[xref] = None
        return max(candidates, key=lambda xref: sum(bool(self.cache[xref] and self.cache[xref].has_glyph(ord(ch))) for ch in text if not ch.isspace()))


class _CellSplitter:
    """Separates the texts of neighbouring cells that the document wrote in one go."""

    def __init__(self, page: fitz.Page, rules: _Rules) -> None:
        self.page = page
        self.rules = rules
        self.letters: dict[tuple[Any, ...], dict[str, Any]] | None = None

    @staticmethod
    def _key(span: dict[str, Any]) -> tuple[Any, ...]:
        return (str(span.get("font", "")), *(round(float(value), 2) for value in span["bbox"]))

    def _letters_of(self, span: dict[str, Any]) -> list[dict[str, Any]]:
        if self.letters is None:
            raw = self.page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
            self.letters = {self._key(found): found for block in raw["blocks"] if block["type"] == 0 for line in block["lines"] for found in line["spans"]}
        return self.letters.get(self._key(span), {}).get("chars", [])

    def split(self, line: dict[str, Any]) -> list[list[dict[str, Any]]]:
        spans = [span for span in line.get("spans", []) if str(span.get("text", "")).strip()]
        x0, y0, x1, y1 = line["bbox"]
        borders = self.rules.crossing(x0, x1, (y0 + y1) / 2)
        if not borders:
            return [spans]
        groups: dict[int, list[dict[str, Any]]] = {}
        for span in spans:
            sx0, _, sx1, _ = span["bbox"]
            letters = self._letters_of(span) if any(sx0 < x < sx1 for x in borders) else []
            if not letters:
                groups.setdefault(bisect.bisect_right(borders, (sx0 + sx1) / 2), []).append(span)
                continue
            pieces: dict[int, list[dict[str, Any]]] = {}
            for letter in letters:
                cx0, _, cx1, _ = letter["bbox"]
                if letter.get("synthetic") and letter["c"].isspace() and any(cx0 <= x <= cx1 for x in borders):
                    continue
                pieces.setdefault(bisect.bisect_right(borders, (cx0 + cx1) / 2), []).append(letter)
            for cell, chars in pieces.items():
                text = "".join(letter["c"] for letter in chars)
                if text.strip():
                    boxes = [letter["bbox"] for letter in chars]
                    bbox = (min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes))
                    groups.setdefault(cell, []).append({**span, "text": text, "bbox": bbox, "origin": chars[0]["origin"]})
        return [groups[cell] for cell in sorted(groups)]


def _read_lines(page: fitz.Page, rules: _Rules) -> list[_Line]:
    """Lines in the order of the document, with the superscripts and subscripts that belong to them."""
    lines: list[_Line] = []
    cells = _CellSplitter(page, rules)
    after_image = False
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            after_image = True
            continue
        for stored in block["lines"]:
            direction = tuple(stored.get("dir", (1, 0)))
            upright = is_upright(direction, stored.get("wmode", 0))
            for spans in cells.split(stored):
                if not spans:
                    continue
                line = _Line(spans, upright, direction if not stored.get("wmode", 0) else (0.0, 0.0), after_image)
                after_image = False
                if lines and not line.after_image and _continues(lines[-1], line, rules):
                    line = _Line(lines[-1].spans + line.spans, True, line.direction, lines[-1].after_image)
                    lines.pop()
                lines.append(line)
    return lines


def _continues(left: _Line, right: _Line, rules: _Rules) -> bool:
    """Whether a fragment goes on with the line because one of them is a superscript or a subscript."""
    if not left.upright or not right.upright:
        return False
    before, after = max(left.spans, key=lambda span: span["bbox"][2]), right.spans[0]
    small, large = sorted((before["size"], after["size"]))
    shift = abs(before["origin"][1] - after["origin"][1])
    gap = right.x0 - before["bbox"][2]
    return (small < 0.9 * large and 0.05 * large < shift < 0.6 * large and abs(left.baseline - right.baseline) < 0.6 * large
            and -0.2 * large < gap < 0.35 * large and not rules.crossing(before["bbox"][2] - 1, right.x0 + 1, (left.y0 + left.y1) / 2))


class _Grouper:
    """Joins lines into paragraphs, looking at each line and the previous one."""

    def __init__(self, lines: list[_Line], rules: _Rules) -> None:
        self.lines = lines
        self.rules = rules
        self.starts = Counter(round(line.x0) for line in lines if line.upright)
        self.edge = max((line.x1 for line in lines if line.upright), default=0.0)
        rows: dict[int, list[_Line]] = {}
        for line in lines:
            if line.upright:
                rows.setdefault(round(line.baseline / 2), []).append(line)
        self.in_row: set[int] = set()  # Lines with something else at their side.
        self.in_table: set[int] = set()  # Those that also have a figure there, which columns of prose do not.
        self.marked: set[int] = set()  # Lines whose bullet or number is a text of its own.
        for key, row in rows.items():
            for line in row:
                others = [other for other in row + rows.get(key + 1, []) + rows.get(key - 1, []) if other is not line and abs(other.baseline - line.baseline) < 1.5]
                if others:
                    self.in_row.add(id(line))
                    if any(_FIGURE.fullmatch(item.text) for item in [line, *others]):
                        self.in_table.add(id(line))
                if any(_ONLY_MARKER.fullmatch(other.text) and 0 < line.x0 - other.x1 < 4 * line.size for other in others):
                    self.marked.add(id(line))

    def group(self) -> list[list[_Line]]:
        paragraphs: list[list[_Line]] = []
        for index, line in enumerate(self.lines):
            if index and not line.after_image and not self._starts(paragraphs[-1], line):
                paragraphs[-1].append(line)
            else:
                paragraphs.append([line])
        return paragraphs

    def _starts(self, paragraph: list[_Line], line: _Line) -> bool:
        above = paragraph[-1]
        if math.dist(above.direction, line.direction) > 0.01 or _BULLET_START.match(line.text) or id(line) in self.marked:
            return True
        size = max(above.size, line.size, 1.0)
        step = line.baseline - above.baseline if line.upright else line.y0 - above.y0
        if not 0.45 * size < step <= 1.45 * size:
            return True
        if max(above.size, line.size) > 1.2 * min(above.size, line.size) or self.rules.between(above, line, size):
            return True
        if abs(line.x0 - above.x0) > 2.5 * size and not self._share_axis(above, line):
            return True
        if {id(above), id(line)} <= self.in_row and {id(above), id(line)} & self.in_table:
            return True
        if None not in (above.bold, line.bold) and above.bold != line.bold and len(paragraph) == 1 and line.x1 - above.x1 > 2 * size:
            return True  # A heading right over its text.
        return self._starts_item(paragraph, line)

    def _share_axis(self, above: _Line, line: _Line) -> bool:
        """Centred or right-aligned lines start at any place, which no other line has."""
        return (min(abs(line.center - above.center), abs(line.x1 - above.x1)) <= _SAME and above.main["font"] == line.main["font"]
                and self.starts[round(above.x0)] == 1 and self.starts[round(line.x0)] == 1)

    def _starts_item(self, paragraph: list[_Line], line: _Line) -> bool:
        """Numbers and dashes also appear at the start of a line by chance, so there has to be another sign."""
        above, first = paragraph[-1], paragraph[0]
        word = line.text.split()[0]
        # The first word would have fitted in the line above, so that line was ended on purpose.
        ended = self.edge - above.x1 > (line.x1 - line.x0) * len(word) / len(line.text) + 1.5 * line.size
        if _NUMBERING.match(line.text):
            listed = bool(_NUMBERING.match(first.text)) and abs(first.x0 - line.x0) < 1.5
            return listed or ended or above.text.endswith((".", ":", ";", "!", "?")) or abs(line.x0 - above.x0) > 0.5 * line.size
        if _NUMBERING.match(first.text) or _BULLET_START.match(first.text):
            hanging = len(paragraph) > 1 and above.x0 - first.x0 > 3
            return abs(line.x0 - first.x0) < 1.5 and (hanging or ended)
        return False


def _spread(values: list[float]) -> float:
    return max(values) - min(values)


def _alignment(paragraph: list[_Line], lines: list[_Line], cells: dict[int, tuple[float, float] | None], width: float) -> str:
    if not all(line.upright for line in paragraph):
        return "left"
    if len(paragraph) == 1:
        return _line_alignment(paragraph[0], lines, cells, width)
    lefts, rights = [line.x0 for line in paragraph], [line.x1 for line in paragraph]
    # The first line can have an indent, or a bullet before the others.
    if _spread(lefts) <= _SAME or len(paragraph) > 2 and _spread(lefts[1:]) <= _SAME:
        full = rights[:-1]
        # Two lines can end at the same place by chance, so they have to match better.
        filled = len(full) > 1 and _spread(full) <= (0.35 if len(full) == 2 else 1.0) and rights[-1] <= max(full) + 1
        return "justify" if filled else "left"
    if _spread(rights) <= _SAME:
        return "right"
    return "center" if _spread([line.center for line in paragraph]) <= _SAME else "left"


def _line_alignment(line: _Line, lines: list[_Line], cells: dict[int, tuple[float, float] | None], width: float) -> str:
    """A single line says nothing about its alignment, but its cell and the lines around it do."""
    cell, others = cells[id(line)], [other for other in lines if other is not line and other.upright]
    if cell:
        peers = [other for other in others if (found := cells[id(other)]) and max(abs(found[0] - cell[0]), abs(found[1] - cell[1])) < 1]
    else:
        peers = [other for other in others if cells[id(other)] is None and other.x0 < line.x1 and other.x1 > line.x0 and abs(other.baseline - line.baseline) < 6 * line.size]
    peers = [other for other in peers if abs((other.x1 - other.x0) - (line.x1 - line.x0)) > 2]
    same_left = sum(abs(other.x0 - line.x0) <= _SAME for other in peers)
    same_right = sum(abs(other.x1 - line.x1) <= _SAME for other in peers)
    same_center = sum(abs(other.center - line.center) <= _SAME for other in peers)
    if same_left and same_left >= max(same_right, same_center):
        return "left"
    if same_right or same_center:
        return "right" if same_right > same_center else "center"
    if cell:
        before, after = line.x0 - cell[0], cell[1] - line.x1
        if abs(before - after) <= 1 and before > 0.8 * line.size:
            return "center"
        return "right" if after <= 1.5 * line.size and before > after + 1.5 * line.size else "left"
    if not others or any(abs(other.x0 - line.x0) <= _SAME for other in others):
        return "left"
    left, right = min(other.x0 for other in others), max(other.x1 for other in others)
    if right - left > line.x1 - line.x0 + 2 * line.size:
        if min(abs(line.center - (left + right) / 2), abs(line.center - width / 2)) <= 1:
            return "center"
        if abs(line.x1 - right) <= _SAME and line.x0 > (left + right) / 2:
            return "right"
    return "left"


def _script(span: dict[str, Any], line: _Line) -> str | None:
    if span is line.main or not line.upright:
        return None
    rise = (line.baseline - span["origin"][1]) / line.size
    smaller = span["size"] < 0.9 * line.size
    if rise > (0.12 if smaller else 0.2) and span["size"] <= line.size * 1.01:
        return "super"
    return "sub" if smaller and rise < -0.05 else None


def describe_text(page: fitz.Page, font_cache: dict[int, fitz.Font | None]) -> list[dict[str, Any]]:
    """Fragments of text of a page, with the paragraph that each one belongs to."""
    rules = _Rules(page)
    lines = _read_lines(page, rules)
    if not lines:
        return []
    fonts = _FontXrefs(page, font_cache)
    own_letters = content_origins(page)
    cells = {id(line): rules.cell(line) if line.upright else None for line in lines}
    blocks: list[dict[str, Any]] = []
    for number, paragraph in enumerate(_Grouper(lines, rules).group()):
        alignment = _alignment(paragraph, lines, cells, page.cropbox.width)
        dx, dy = paragraph[0].direction
        rotation = None if paragraph[0].upright or not (dx or dy) else round(math.degrees(math.atan2(dy, dx)), 2)
        for line in paragraph:
            for span in line.spans:
                text = str(span["text"])
                x0, y0, x1, y1 = span["bbox"]
                script = _script(span, line)
                blocks.append(
                    {
                        # Some fonts map the space glyph to a no-break space, which neither wraps nor matches a search.
                        "text": text.replace("\u00a0", " "),
                        "bounds": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
                        "font": span.get("font", "Helvetica"),
                        "font_xref": fonts.find(str(span.get("font", "")), text),
                        "ascender": span.get("ascender"),
                        "descender": span.get("descender"),
                        "size": span.get("size", 11),
                        "color": span.get("color", 0),
                        "paragraph_id": number,
                        "origin": list(span.get("origin", (x0, y1))),
                        "flags": span.get("flags", 0),
                        "alignment": alignment,
                        **({"rotation": rotation} if rotation is not None else {}),
                        **({"script": script} if script else {}),
                        # Text that the engine cannot rewrite yet, with the reason to show.
                        **({"locked_reason": DIRECTION_REASON} if not line.upright
                           else {"locked_reason": ANNOTATION_REASON} if own_letters is not None and tuple(round(value) for value in span["origin"]) not in own_letters else {}),
                    }
                )
    return blocks
