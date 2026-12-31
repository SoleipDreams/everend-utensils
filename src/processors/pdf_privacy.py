"""Hides personal data in PDF files: proposes what it found and censors only what was confirmed.

The proposal and the censorship are separate runs over the same file. What travels between them are
identifiers made of the file fingerprint and a position, never a value. The removal itself belongs to
the PDF editor; this module adds what would give the same value away elsewhere in the file and checks
the copy before delivering it.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from bisect import bisect_left, bisect_right
from collections import Counter, OrderedDict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from urllib.parse import unquote

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]

from . import pdf_signature
from .ocr_engine import OcrSession, OcrUnavailable, OcrWord
from .pdf_editor_processor import PDFEditorProcessor
from .pdf_processor import PDFProcessor
from .pdf_tools import PDFTools
from .personal_data import CATEGORIES, LABELS, Match, Needles, SearchableText, Value, cover, custom_value, detect, mask, plain

Report = Callable[[int], None]

_FLAGS = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_CID_FOR_UNKNOWN_UNICODE
_TEXT_WIDGETS = {fitz.PDF_WIDGET_TYPE_TEXT, fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX}
_READ_AREA = 0.10  # Part of the page from which a picture is read as if it were a scan.
_NOTICE_AREA = 0.005  # Smaller pictures are bullets and ornaments.
_CONTEXT = 45
_MARKED = {"text", "scan", "field", "picture"}  # Places that get a black area. Notes and links are deleted instead, without covering what is below.

# Words read from scanned pages, so that applying does not read them again. Only in memory, and dropped after applying.
_ocr_cache: OrderedDict[tuple[str, int, str], list[OcrWord]] = OrderedDict()
_OCR_CACHE_PAGES = 400


@dataclass
class Finding:
    identifier: str
    category: str
    sure: bool
    value: Value
    page: int | None  # From zero. None: something of the whole document, such as its title.
    place: str  # text, scan, picture, field, note, link or document
    text: str
    before: str = ""
    after: str = ""
    boxes: list[fitz.Rect] = field(default_factory=list)  # Without rotation, as the editor expects them.


@dataclass
class Analysis:
    path: Path
    fingerprint: str
    page_count: int = 0
    findings: list[Finding] = field(default_factory=list)
    shapes: dict[int, tuple[fitz.Rect, fitz.Matrix]] = field(default_factory=dict)
    scanned: list[int] = field(default_factory=list)
    unread: list[int] = field(default_factory=list)
    unclear: list[int] = field(default_factory=list)  # Read, but with something like text that was not recognised.
    unread_reason: str = ""
    attachments: int = 0
    hidden_layers: bool = False
    signatures: int = 0
    missing_words: list[int] = field(default_factory=list)

    def groups(self) -> dict[Value, list[Finding]]:
        result: dict[Value, list[Finding]] = {}
        for finding in self.findings:
            result.setdefault(finding.value, []).append(finding)
        return result


# ------------------------------------------------------------------ Text with its place


@dataclass
class _Line:
    start: int
    end: int
    box: fitz.Rect


class _PageText:
    """The text of a page in reading order. Pieces far apart in a row are separated by a tab, and distant lines by an empty one."""

    def __init__(self) -> None:
        self.text = ""
        self.lines: list[_Line] = []
        self._size = 0
        self._chunks: list[str] = []
        self._previous: tuple[fitz.Rect, Any, bool] | None = None

    def _begin(self, box: fitz.Rect, block: Any, level: bool) -> None:
        separator = ""
        if self._previous:
            last, last_block, last_level = self._previous
            height = max(1.0, min(last.height, box.height))
            separator = "\n" if last_block == block else "\n\n"
            if level and last_level:
                if abs((last.y0 + last.y1) - (box.y0 + box.y1)) / 2 < height * 0.4 and box.x0 >= last.x0:
                    separator = " " if box.x0 - last.x1 < height * 2.5 else "\t"
                elif separator == "\n\n" and -height < box.y0 - last.y1 < height * 0.9 and box.x0 < last.x1 and last.x0 < box.x1:
                    separator = "\n"
        self._add(separator)
        self._previous = (box, block, level)

    def _add(self, text: str) -> None:
        self._chunks.append(text)
        self._size += len(text)

    def _finish(self) -> None:
        self.text = "".join(self._chunks)

    def boxes(self, start: int, end: int) -> list[fitz.Rect]:
        raise NotImplementedError


class _NativeText(_PageText):
    def __init__(self, page: fitz.Page) -> None:
        super().__init__()
        self._page = page
        self._spans: list[tuple[int, int, int, int, int]] = []
        self._characters: list[Any] | None = None
        self._scan_layer: list[fitz.Rect] | None = None
        # Without a limit, so that text outside the visible page is found as well.
        self._textpage = page.get_textpage(clip=fitz.INFINITE_RECT(), flags=_FLAGS)
        for block_index, block in enumerate(self._textpage.extractDICT()["blocks"]):
            for line_index, line in enumerate(block.get("lines", ())):
                self._begin(fitz.Rect(line["bbox"]), block_index, abs(line["dir"][1]) < 0.02 and line["dir"][0] > 0)
                begun = self._size
                for span_index, span in enumerate(line["spans"]):
                    self._spans.append((self._size, self._size + len(span["text"]), block_index, line_index, span_index))
                    self._add(span["text"])
                self.lines.append(_Line(begun, self._size, fitz.Rect(line["bbox"])))
        self._starts = [span[0] for span in self._spans]
        self._finish()

    @property
    def garbled(self) -> bool:
        """Fonts that do not say which letters they draw."""
        unknown = len(re.findall(r"[\ufffd\ue000-\uf8ff\x00-\x08\x0e-\x1f]", self.text))
        return unknown > len(re.findall(r"\S", self.text)) * 0.1

    def boxes(self, start: int, end: int) -> list[fitz.Rect]:
        if self._characters is None:
            self._characters = self._textpage.extractRAWDICT()["blocks"]
        result: list[fitz.Rect] = []
        for first, last, block, line_index, span_index in self._spans[max(0, bisect_right(self._starts, start) - 1):bisect_left(self._starts, end)]:
            if last <= start:
                continue
            line = self._characters[block]["lines"][line_index]
            straight = min(abs(value) for value in line["dir"]) < 0.02
            characters = line["spans"][span_index]["chars"][max(0, start - first):end - first]
            boxes = [character["bbox"] for character in characters if not character["c"].isspace()]
            if straight and boxes:
                left, top, right, bottom = zip(*boxes)
                result.append(self._fit(fitz.Rect(min(left), min(top), max(right), max(bottom)), abs(line["dir"][0]) > 0.5))
            else:  # The frame of a slanted line would cover its neighbours.
                result.extend(fitz.Rect(box) for box in boxes)
        return result

    def _fit(self, box: fitz.Rect, horizontal: bool) -> fitz.Rect:
        """The box of a letter includes the space between lines, where the neighbours are. In a scan the pixels matter."""
        if self._scan_layer is None:
            self._scan_layer = []
            if self._page.get_images():
                self._scan_layer = [fitz.Rect(span["bbox"]) for span in self._page.get_texttrace() if span["type"] == 3]
        center = (box.tl + box.br) / 2
        if any(center in area for area in self._scan_layer):
            return box + (-1, -1, 1, 1)
        if horizontal:
            return box + (0, box.height * 0.12, 0, -box.height * 0.12)
        return box + (box.width * 0.12, 0, -box.width * 0.12, 0)


class _ScannedText(_PageText):
    def __init__(self, page: fitz.Page, words: list[OcrWord], zoom: float) -> None:
        super().__init__()
        self._turn = page.derotation_matrix
        self._words: list[tuple[int, int, fitz.Rect, int]] = []
        line = None
        for word in words:
            box = fitz.Rect(word.x, word.y, word.x + word.width, word.y + word.height) / zoom
            if word.line == line:
                gap = box.x0 - self._words[-1][2].x1
                self._add("\t" if gap > box.height * 2.5 else " ")
                self.lines[-1].end = self._size + len(word.text)
                self.lines[-1].box |= box
                self._previous = (self.lines[-1].box, 0, True)
            else:
                self._begin(box, 0, True)
                self.lines.append(_Line(self._size, self._size + len(word.text), fitz.Rect(box)))
                line = word.line
            self._words.append((self._size, self._size + len(word.text), box, word.line))
            self._add(word.text)
        self._finish()

    def boxes(self, start: int, end: int) -> list[fitz.Rect]:
        lines: dict[int, fitz.Rect] = {}  # One area for each line, since the gaps would tell how long each word is.
        for first, last, box, line in self._words:
            if last <= start or first >= end:
                continue
            # Letters have no box of their own, so the cut leaves some room for wide ones.
            step = box.width / max(1, last - first)
            left = box.x0 if start <= first else box.x0 + (start - first - 0.6) * step
            right = box.x1 if end >= last else box.x0 + (end - first + 0.6) * step
            part = fitz.Rect(max(box.x0, left), box.y0, min(box.x1, right), box.y1) + (-1.5, -1.5, 1.5, 1.5)
            lines[line] = lines[line] | part if line in lines else part
        return [area * self._turn for area in lines.values()]


# --------------------------------------------------------------------- Analysis


def _open_whole(path: Path) -> fitz.Document:
    """Open a PDF with every layer visible, because the text of a hidden one can be copied as well."""
    document = PDFProcessor._open(path)
    if not document.is_pdf:
        document.close()
        raise ValueError("El archivo está dañado o no es un PDF válido.")
    if document.get_ocgs():
        document.xref_set_key(document.pdf_catalog(), "OCProperties", "null")
        data = document.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
        document.close()
        document = fitz.open(stream=data, filetype="pdf")
    return document


def _labelled_cells(page_text: _PageText) -> list[Match]:
    """Values whose label is in another cell: the header of their column or the cell on their left."""
    text, found = page_text.text, []
    labels, cells = [], []
    for line in page_text.lines:
        content = text[line.start:line.end]
        name = next((name for name, pattern in LABELS.items() if len(content) <= 40 and pattern.search(content)), None)
        if name and sum(character.isdigit() for character in content) < 4:
            labels.append((name, line, content.strip().rstrip(":")))
        elif content.strip():
            cells.append(line)
    if not labels:
        return []

    def read(label: str, line: _Line, name: str) -> bool:
        head = f"{label}: "
        matches = [match for match in detect(head + text[line.start:line.end]) if match.start >= len(head) and (match.category == name or match.sure)]
        found.extend(replace(match, start=match.start - len(head) + line.start, end=match.end - len(head) + line.start) for match in matches)
        return bool(matches)

    every = sorted([*((line, True) for _, line, _ in labels), *((line, False) for line in cells)], key=lambda entry: entry[0].box.y0)
    for name, label, content in labels:
        middle = (label.box.y0 + label.box.y1) / 2
        beside = [entry for entry in every if entry[0].box.y0 < middle < entry[0].box.y1 and entry[0].box.x0 >= label.box.x1 - 1]
        if beside:
            nearest, is_label = min(beside, key=lambda entry: entry[0].box.x0)
            if not is_label and nearest.box.x0 - label.box.x1 < 260:
                read(content, nearest, name)
        for line, is_label in every:
            shared = min(line.box.x1, label.box.x1) - max(line.box.x0, label.box.x0)
            if line.box.y0 < label.box.y1 - 2 or shared < 0.4 * min(line.box.width, label.box.width):
                continue
            if is_label:
                break
            numeric = not re.search(r"[^\W\d_]{3}", text[line.start:line.end])
            if not read(content, line, name) and not numeric or name == "address":
                break  # The column ends with the first text that is something else.
    return found


def _merge(matches: Iterable[Match]) -> list[Match]:
    """The best explanation of each place. An address keeps the numbers inside as findings of their own."""
    result: list[Match] = []
    for match in sorted(matches, key=lambda item: (not item.sure, -(item.end - item.start))):
        if not any(match.start < other.end and other.start < match.end and "address" not in {match.category, other.category}
                   or (match.start, match.end) == (other.start, other.end) for other in result):
            result.append(match)
    return result


class _Analyzer:
    def __init__(self, path: Path, words: list[str], read_images: bool, language: str, report: Report, token: Any, session_factory: Callable[[str], Any] | None) -> None:
        self.path, self.report, self.token = path, report, token
        self.read_images, self.language, self.session_factory = read_images, language, session_factory or OcrSession
        self.custom = [custom_value(word) for word in words]
        self.fingerprint = PDFEditorProcessor.fingerprint(path)
        self.result = Analysis(path, self.fingerprint)
        self.prefix = _path_key(path) + self.fingerprint[:12]
        self.found: dict[str, Finding] = {}
        self.occupied: dict[tuple[int | None, Value], list[tuple[Any, int, int]]] = {}
        self.over: dict[tuple[int | None, Value], list[Finding]] = {}  # Fields and notes, whose text is also read as part of the page.
        # Every text where a value may appear again, with the way to describe a finding in it.
        self.sources: list[tuple[str, Callable[[Match], None]]] = []
        self.session: Any = None

    # -- Findings

    def _add(self, match: Match, page: int | None, place: str, text: str, boxes: list[fitz.Rect], owner: Any, serial: str = "") -> None:
        if page is not None and not boxes:
            return
        ranges = self.occupied.setdefault((page, match.value), [])
        if any(owner == other and match.start < end and start < match.end for other, start, end in ranges):
            return
        if place == "text" and any(abs(box & other.boxes[0]) > abs(box) / 2 for box in boxes for other in self.over.get((page, match.value), ())):
            return
        ranges.append((owner, match.start, match.end))
        if page is None:
            identifier = f"{self.prefix}-d-{serial}-{match.start}"
        else:
            area = fitz.Rect(boxes[0])
            for box in boxes[1:]:
                area |= box
            identifier = f"{self.prefix}-p{page + 1}-" + "-".join(str(round(value)).replace("-", "n") for value in (area.x0, area.y0, area.width, area.height))
            if place == "link":
                identifier += "-l"
        known = self.found.get(identifier)
        if known and known.value != match.value:
            identifier += f"-{sum(key.startswith(identifier) for key in self.found)}"
            known = None
        if known:  # Text drawn twice in the same place, such as an imitation of bold.
            known.sure = known.sure or match.sure
            return
        self.found[identifier] = Finding(
            identifier, match.category, match.sure, match.value, page, place, text[match.start:match.end],
            text[max(0, match.start - _CONTEXT):match.start], text[match.end:match.end + _CONTEXT], boxes,
        )
        if place in {"field", "note"}:
            self.over.setdefault((page, match.value), []).append(self.found[identifier])

    def _source(self, text: str, page: int | None, place: str, boxes: Callable[[int, int], list[fitz.Rect]], matches: Iterable[Match], owner: Any, serial: str = "") -> None:
        text = plain(text)  # Same length. A soft hyphen would not be seen in the list.

        def add(match: Match) -> None:
            self._add(match, page, place, text, boxes(match.start, match.end), owner, serial)

        if text.strip():
            self.sources.append((text, add))
            for match in matches:
                add(match)

    # -- Pages

    def run(self) -> Analysis:
        document = _open_whole(self.path)
        try:
            result = self.result
            result.page_count = document.page_count
            with PDFProcessor._open(self.path) as original:
                result.attachments = original.embfile_count()
                result.hidden_layers = any(not layer["on"] for layer in (original.get_ocgs() or {}).values())
            result.signatures = len(_signatures(self.path))
            for page in document:
                self.token.raise_if_cancelled()
                self._page(page)
                self.report(int(85 * (page.number + 1) / document.page_count))
            self._document(document)
            self._repeated()
        finally:
            if self.session is not None:
                self.session.close()
            document.close()
        result.findings = sorted(self.found.values(), key=self._order)
        certain = {finding.value for finding in result.findings if finding.sure}
        for finding in result.findings:
            finding.sure = finding.value in certain
        present = {finding.value for finding in result.findings}
        result.missing_words = [index for index, value in enumerate(self.custom) if value not in present]
        return result

    def _order(self, finding: Finding) -> tuple[Any, ...]:
        if finding.page is None:
            return True, 0, 0.0, 0.0
        shown = (finding.boxes[0] * self.result.shapes[finding.page][1]).normalize()
        return False, finding.page, round(shown.y0), shown.x0

    def _page(self, page: fitz.Page) -> None:
        native = _NativeText(page)
        number = page.number
        self.result.shapes[number] = fitz.Rect(page.rect), fitz.Matrix(page.rotation_matrix)
        for widget in page.widgets() or []:
            value = widget.field_value
            if widget.field_type in _TEXT_WIDGETS and isinstance(value, str) and value.strip():
                beside = self._beside(native, widget.rect)
                heads = [str(widget.field_label or ""), re.sub(r"[_\W]+", " ", str(widget.field_name or "")), beside]
                area = fitz.Rect(widget.rect)
                matches = [match for head in ["", *filter(None, heads)] for match in self._within(head, value)]
                self._source(value, number, "field", lambda _start, _end, area=area: [area], _merge(matches), f"field-{widget.xref}")
        for annot in page.annots() or []:
            if annot.type[1] == "FileAttachment":
                self.result.attachments += 1
            note = "\n\n".join(str(annot.info.get(key) or "") for key in ("content", "subject", "title")).replace("\r", "\n").strip()
            area = fitz.Rect(annot.rect)
            self._source(note, number, "note", lambda _start, _end, area=area: [area], _merge(detect(note)), f"note-{annot.xref}")
        # What fields and notes show is also part of the text of the page, so it goes after them.
        self._source(native.text, number, "text", native.boxes, _merge([*detect(native.text), *_labelled_cells(native)]), "text")
        self._pictures(page, native)
        for link in page.get_links():
            address = unquote(str(link.get("uri") or ""))
            text = re.sub(r"^(?:mailto|tel|sms):", lambda head: "tel: " if head[0] != "mailto:" else "", address)
            area = fitz.Rect(link["from"])
            self._source(text, number, "link", lambda _start, _end, area=area: [area], _merge(match for match in detect(text) if match.category != "address"), f"link-{link['xref']}")

    @staticmethod
    def _within(head: str, value: str) -> Iterator[Match]:
        head = f"{head}: " if head else ""
        for match in detect(head + value):
            if match.start >= len(head):
                yield replace(match, start=match.start - len(head), end=match.end - len(head))

    @staticmethod
    def _beside(native: _PageText, area: fitz.Rect) -> str:
        """The printed label of a form field: what is written on its left or, failing that, just above."""
        middle = (area.y0 + area.y1) / 2
        left = [line for line in native.lines if line.box.y0 - 2 < middle < line.box.y1 + 2 and 0 <= area.x0 - line.box.x1 + 3 < 180]
        above = [line for line in native.lines if 0 <= area.y0 - line.box.y1 + 4 < 20 and line.box.x0 < area.x1 and area.x0 < line.box.x1]
        line = max(left, key=lambda item: item.box.x1, default=None) or max(above, key=lambda item: item.box.y1, default=None)
        return native.text[line.start:line.end].strip().rstrip(":")[-60:] if line else ""

    def _pictures(self, page: fitz.Page, native: _NativeText) -> None:
        """Read the pages that are pictures. The ones left without reading are told apart, because they may hide anything."""
        size = max(1.0, abs(page.rect))
        shown = page.rect * page.derotation_matrix
        pictures = [fitz.Rect(image["bbox"]) & shown for image in page.get_image_info()]
        areas = [abs(picture) / size for picture in pictures]
        largest = max(areas, default=0.0)
        if not (PDFTools.needs_ocr(page) or native.garbled or largest >= _READ_AREA):
            if largest >= _NOTICE_AREA:
                self._skip(page, pictures, self.result.unread_reason or "small")
            return
        if not self.read_images:
            self._skip(page, pictures, "off")
            return
        words, zoom = self._recognize(page)
        if words is None:
            self._skip(page, pictures, self.result.unread_reason)
            return
        self.result.scanned.append(page.number)
        visible = [fitz.Rect(span["bbox"]) * page.rotation_matrix for span in page.get_texttrace() if span["type"] != 3] if native.text.strip() else []
        unclear = _unread_text(page, [fitz.Rect(word.x, word.y, word.x + word.width, word.y + word.height) / zoom for word in words] + ([] if native.garbled else visible))
        if unclear:
            self.result.unclear.append(page.number)
            for box in unclear:
                self._unread(page.number, box * page.derotation_matrix, f"text-{page.number}")
        if not native.garbled:
            words = [word for word in words if not any(fitz.Point(word.x + word.width / 2, word.y + word.height / 2) / zoom in box for box in visible)]
        scan = _ScannedText(page, words, zoom)

        def boxes(start: int, end: int) -> list[fitz.Rect]:
            return scan.boxes(start, end)

        matches = []
        for match in _merge([*detect(scan.text), *_labelled_cells(scan)]):
            if not self._same_place(match.value, page.number, boxes(match.start, match.end)):
                matches.append(match)
        self._source(scan.text, page.number, "scan", boxes, matches, "scan")

    def _skip(self, page: fitz.Page, pictures: list[fitz.Rect], reason: str) -> None:
        self.result.unread.append(page.number)
        self.result.unread_reason = reason
        for picture in pictures:
            if abs(picture) >= _NOTICE_AREA * abs(page.rect):
                self._unread(page.number, picture, "picture")  # The same logo on every page counts as one.

    def _unread(self, page: int, box: fitz.Rect, name: str) -> None:
        """An area that nobody read is offered as well, so that the person can look at it and hide it."""
        value = Value(f"unread-{name}-" + "-".join(str(round(side)) for side in box), False)
        self._add(Match("unread", 0, 0, False, value), page, "picture", "", [box], value.key)

    def _same_place(self, value: Value, page: int, boxes: list[fitz.Rect]) -> bool:
        """A scan with a text layer has each value twice. Both areas are hidden, since the layer may be out of place."""
        for finding in self.found.values():
            if finding.page == page and finding.value == value and finding.place == "text" and any(box.intersects(other) for box in boxes for other in finding.boxes):
                finding.boxes = [*finding.boxes, *boxes]
                return True
        return False

    def _recognize(self, page: fitz.Page) -> tuple[list[OcrWord] | None, float]:
        key = (self.fingerprint, page.number, self.language)
        try:
            if self.session is None and key not in _ocr_cache:
                self.session = self.session_factory(self.language)
            limit = self.session.max_dimension if self.session is not None else 10000
            zoom = _zoom(page, limit)
            if key in _ocr_cache:
                words = _ocr_cache[key]
                zoom = words[0].height if words else zoom  # The first entry keeps the scale.
                return words[1:], zoom
            words = _read_page(page, self.session, zoom)
        except OcrUnavailable:
            self.result.unread_reason = "unavailable"
            return None, 1
        except Exception:  # noqa: BLE001 - an unreadable page does not stop the others, and it is reported
            self.result.unread_reason = self.result.unread_reason or "failed"
            return None, 1
        _ocr_cache[key] = [OcrWord("", 0, 0, 0, zoom), *words]
        while len(_ocr_cache) > _OCR_CACHE_PAGES:
            _ocr_cache.popitem(last=False)
        return words, zoom

    # -- The rest of the file

    def _document(self, document: fitz.Document) -> None:
        for name in ("title", "author", "subject", "keywords"):
            text = str((document.metadata or {}).get(name) or "")
            self._source(text, None, "document", lambda _start, _end: [], _merge(detect(text)), name, name)
        for index, (_level, title, _page) in enumerate(document.get_toc(simple=True)):
            serial = f"b{index}"
            self._source(title, None, "document", lambda _start, _end: [], _merge(detect(title)), serial, serial)

    def _repeated(self) -> None:
        """Every other place with a value already found, also where nothing around it tells what it is."""
        known: dict[Value, tuple[str, bool]] = {value: ("custom", True) for value in self.custom if value}
        for finding in self.found.values():
            category, sure = known.get(finding.value, (finding.category, finding.sure))
            known[finding.value] = (finding.category if category == "custom" else category, sure or finding.sure)
        needles = Needles(known)
        if not needles:
            return
        for index, (text, add) in enumerate(self.sources):
            if index % 50 == 0:
                self.token.raise_if_cancelled()
                self.report(85 + int(15 * index / len(self.sources)))
            for value, start, end in SearchableText(text).find_all(needles):
                category, sure = known[value]
                add(Match(category, start, end, sure, value))


def _zoom(page: fitz.Page, limit: float) -> float:
    return min(300 / 72, (limit - 2) / max(page.rect.width, page.rect.height))


def _read_page(page: fitz.Page, session: Any, zoom: float) -> list[OcrWord]:
    with tempfile.TemporaryDirectory(prefix="everend-ocr-") as workspace:
        image = Path(workspace) / "page.png"
        page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False).save(image)
        return session.recognize(image)


def _unread_text(page: fitz.Page, known: list[fitz.Rect]) -> list[fitz.Rect]:
    """Marks that look like lines of text and that neither the reader nor the page explain."""
    try:
        import cv2
        import numpy
    except ImportError:
        return []
    zoom = 100 / 72
    pixels = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False, colorspace=fitz.csGRAY)
    image = numpy.frombuffer(pixels.samples, dtype=numpy.uint8).reshape(pixels.height, pixels.stride)[:, : pixels.width]
    ink = cv2.adaptiveThreshold(cv2.GaussianBlur(image, (3, 3), 0), 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    for box in known:
        x0, y0, x1, y1 = (int(value * zoom) for value in box)
        ink[max(0, y0 - 3):y1 + 4, max(0, x0 - 4):x1 + 5] = 0
    joined = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 3)))
    found = []
    for contour in cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, width, height = cv2.boundingRect(contour)
        filled = float((ink[y:y + height, x:x + width] > 0).mean())
        if 6 <= height <= 45 and width >= max(28, 2.5 * height) and 0.12 <= filled <= 0.7:
            found.append(fitz.Rect(x, y, x + width, y + height) / zoom + (-1, -1, 1, 1))
    return sorted(found, key=lambda box: (box.y0, box.x0))[:40]


def _signatures(path: Path) -> list[dict[str, Any]]:
    try:
        return pdf_signature.inspect_signatures(path)
    except Exception:  # noqa: BLE001 - the export explains the problem, if there is one
        return []


def _path_key(path: Path) -> str:
    """Tells the files of a batch apart. Their paths are already in the history."""
    return hashlib.sha256(os.path.normcase(str(path.resolve())).encode("utf-8")).hexdigest()[:6]


def analyze(path: Path, params: dict[str, Any], report: Report, token: Any, session_factory: Callable[[str], Any] | None = None) -> Analysis:
    words = [str(word) for word in params.get("private_words") or []]
    return _Analyzer(path, words, bool(params.get("read_images", True)), str(params.get("ocr_language") or "auto"), report, token, session_factory).run()


# --------------------------------------------------------------------- Proposal


def plan_personal_data(files: list[Path], params: dict[str, Any], report: Report, token: Any) -> dict[str, Any]:
    """What was found in each file. A proposal that ends in the history (``preview_only``) carries masked values."""
    masked = bool(params.get("preview_only"))
    entries = []
    for index, path in enumerate(files):
        token.raise_if_cancelled()
        try:
            analysis = analyze(path, params, lambda value, done=index: report(int((done + value / 100) * 100 / len(files))), token)
        except Exception as exc:  # noqa: BLE001 - one bad file does not stop the others
            token.raise_if_cancelled()
            entries.append({"input": str(path), "error": str(exc), "findings": []})
            continue
        entries.append(_describe(analysis, masked))
    return {"files": entries}


def _share(box: fitz.Rect, page: fitz.Rect) -> list[float] | None:
    """A place as parts of the page as it is seen: left, top, width and height from 0 to 1."""
    shown = fitz.Rect(box).normalize() & page
    if shown.is_empty:
        return None
    return [round((shown.x0 - page.x0) / page.width, 4), round((shown.y0 - page.y0) / page.height, 4), round(shown.width / page.width, 4), round(shown.height / page.height, 4)]


def _describe(analysis: Analysis, masked: bool) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "input": str(analysis.path),
        "error": None,
        "page_count": analysis.page_count,
        "scanned_pages": [page + 1 for page in analysis.scanned],
        "unread_pages": [page + 1 for page in analysis.unread],
        "unread_reason": analysis.unread_reason,
        "unclear_pages": [page + 1 for page in analysis.unclear],
        "attachments": analysis.attachments,
        "hidden_layers": analysis.hidden_layers,
        "signatures": analysis.signatures,
        "missing_words": analysis.missing_words,
    }
    groups = analysis.groups()
    if masked:
        entry["notices"] = _notices(analysis)
        entry["findings"] = [
            {
                "id": items[0].identifier,
                "category": items[0].category,
                "confidence": "sure" if items[0].sure else "possible",
                "value": mask(items[0].category, items[0].text),
                "places": len(items),
                "pages": sorted({item.page + 1 for item in items if item.page is not None}),
            }
            for items in groups.values()
        ]
        return entry
    numbers = {value: f"g{index}" for index, value in enumerate(groups)}
    entry["findings"] = []
    for finding in analysis.findings:
        areas: list[list[float]] = []
        if finding.page is not None:
            rect, turn = analysis.shapes[finding.page]
            areas = [area for area in (_share(box * turn, rect) for box in finding.boxes) if area]
        entry["findings"].append(
            {
                "id": finding.identifier,
                "group": numbers[finding.value],
                "category": finding.category,
                "confidence": "sure" if finding.sure else "possible",
                "page": None if finding.page is None else finding.page + 1,
                "place": finding.place,
                "text": finding.text,
                "before": re.sub(r"\s+", " ", finding.before),
                "after": re.sub(r"\s+", " ", finding.after),
                "areas": areas,
            }
        )
    return entry


def _pages(numbers: list[int]) -> str:
    shown = ", ".join(str(number + 1) for number in numbers[:12])
    return shown + (f" y {len(numbers) - 12} más" if len(numbers) > 12 else "")


def _notices(analysis: Analysis) -> list[str]:
    notices = []
    if analysis.unread:
        reason = {
            "unavailable": "porque el reconocimiento de texto no está disponible",
            "off": "porque se pidió no leerlas",
            "failed": "porque falló el reconocimiento de texto",
        }.get(analysis.unread_reason, "porque ocupan poco de la página")
        notices.append(f"Hay imágenes que no se leyeron, {reason}. Pueden contener datos personales. Páginas: {_pages(analysis.unread)}.")
    if analysis.scanned:
        notices.append(f"Estas páginas se leyeron a partir de una imagen y puede faltar algún dato: {_pages(analysis.scanned)}.")
    if analysis.unclear:
        notices.append(f"En estas páginas hay algo que parece texto y no se pudo leer. Míralas con atención: {_pages(analysis.unclear)}.")
    if analysis.attachments:
        notices.append("El PDF lleva archivos adjuntos. No se revisan y la copia no los incluye.")
    if analysis.hidden_layers:
        notices.append("El PDF tiene capas ocultas. Su contenido queda visible en la copia.")
    if analysis.missing_words:
        notices.append(f"No se encontraron estas palabras indicadas, por su orden: {', '.join(str(index + 1) for index in analysis.missing_words)}.")
    return notices


# ------------------------------------------------------------------------ Applying


def validate_redaction(params: dict[str, Any]) -> None:
    unknown = set(params.get("categories") or []) - set(CATEGORIES)
    if unknown:
        raise ValueError(f"Categoría de datos no reconocida: {sorted(unknown)[0]}.")
    if not any(params.get(name) for name in ("confirm", "categories", "private_words")):
        raise ValueError("Confirma al menos un dato para ocultar.")


def _choose(analysis: Analysis, params: dict[str, Any]) -> list[Finding]:
    confirmed = params.get("confirm")
    if confirmed is None or not confirmed and (params.get("categories") or params.get("private_words")):
        categories = set(params.get("categories") or [])
        words = {custom_value(str(word)) for word in params.get("private_words") or []}
        return [item for item in analysis.findings if item.value in words or item.category in categories and (item.sure or params.get("include_possible"))]

    fingerprint, own = analysis.fingerprint[:12], _path_key(analysis.path)
    of_path = [identifier for identifier in confirmed if identifier[:6] == own]
    mine = {identifier for identifier in of_path or confirmed if identifier[6:18] == fingerprint}
    if len(mine) < len(set(of_path)):
        raise ValueError("El archivo cambió después de revisarlo. Vuelve a buscar los datos y confirma de nuevo.")
    known = {item.identifier for item in analysis.findings}
    if mine - known:
        raise ValueError("Algunos datos confirmados ya no se encuentran con estos ajustes. Vuelve a buscar los datos y confirma de nuevo.")
    values = {item.value for item in analysis.findings if item.identifier in mine} if params.get("same_value", True) else set()
    return [item for item in analysis.findings if item.identifier in mine or item.value in values]


def redact_personal_data(
    source: Path, name_output: Callable[[str], Path], params: dict[str, Any], report: Report, token: Any, session_factory: Callable[[str], Any] | None = None,
) -> tuple[list[Path], dict[str, Any]]:
    """Write a copy without the confirmed data, or nothing at all if some of it could still be read.

    ``name_output`` turns the name of the original, also without the data, into the path of the copy.
    """
    analysis = analyze(source, params, lambda value: report(int(value * 0.4)), token, session_factory)
    chosen = _choose(analysis, params)
    summary = {
        "hidden": len(chosen),
        "by_category": dict(Counter(item.category for item in chosen)),
        "pages": sorted({item.page + 1 for item in chosen if item.page is not None}),
        "scanned_pages": [page + 1 for page in analysis.scanned],
        "unread_pages": [page + 1 for page in analysis.unread],
        "unread_reason": analysis.unread_reason,
        "unclear_pages": [page + 1 for page in analysis.unclear],
        "attachments": analysis.attachments,
        "hidden_layers": analysis.hidden_layers,
        "left": 0,
        "lost_neighbours": [],
        "linked": False,
    }
    if not chosen:
        return [], {"privacy": summary, "warnings": _notices(analysis), "note": "No había datos confirmados en este archivo, así que no se creó una copia."}

    selected = {item.identifier for item in chosen}
    groups = analysis.groups()
    # A value that someone decided to leave somewhere is only checked where it was hidden.
    whole = [value for value, items in groups.items() if all(item.identifier in selected for item in items)]
    kept = [item for item in analysis.findings if item.identifier not in selected]
    chosen_values = {item.value for item in chosen}
    summary["left"] = sum(item.value in chosen_values for item in kept)
    summary["linked"] = any(value.is_code and len(value.key) >= 8 and value.key in item.value.key and value != item.value for value in chosen_values for item in kept)

    warnings: list[str] = []
    details: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="everend-privacy-") as workspace:
        censored, clean = Path(workspace) / "censored.pdf", Path(workspace) / "clean.pdf"
        marks = [
            {"id": f"{item.identifier}-{index}", "page_id": f"source-{item.page}", "type": "redaction", "z_index": 0, "payload": {}, "style": {"fill": "#000000"},
             "bounds": {"x": box.x0, "y": box.y0, "width": box.width, "height": box.height}}
            for item in chosen if item.place in _MARKED for index, box in enumerate(item.boxes)
        ]
        if marks:
            with PDFProcessor._open(source) as document:
                metadata = {name: cover(str((document.metadata or {}).get(name) or ""), whole) for name in ("title", "author", "subject", "keywords", "creator")}
            exported = PDFEditorProcessor().export(
                source, censored,
                {"schema_version": 1, "source": {"fingerprint": analysis.fingerprint}, "objects": marks, "document_operations": {"metadata": metadata}, "export_options": {"signatures": "remove"}},
                progress_callback=lambda value: report(40 + int(value * 0.35)), cancellation_token=token,
            )
            warnings.extend(exported["warnings"])
            if exported["removed_signatures"]:
                details["removed_signatures"] = exported["removed_signatures"]
        else:
            details = pdf_signature.removal_details(_signatures(source))
            warnings.extend(details.pop("warnings", []))
            shutil.copyfile(source, censored)
        token.raise_if_cancelled()
        with PDFProcessor._open(censored) as document:
            _clean_document(document, whole, [item for item in chosen if item.place not in _MARKED])
            token.raise_if_cancelled()
            document.save(clean, garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
        report(82)
        summary["lost_neighbours"] = _verify(clean, analysis, chosen, whole, params, token, session_factory)
        report(97)
        token.raise_if_cancelled()
        output = name_output(cover(source.stem, whole, "XXX"))
        _deliver(clean, output)
    for key in [key for key in _ocr_cache if key[0] == analysis.fingerprint]:
        _ocr_cache.pop(key, None)

    if summary["left"]:
        warnings.append(f"Un dato oculto sigue visible en {summary['left']} {'lugar' if summary['left'] == 1 else 'lugares'} que no se marcaron.")
    if summary["linked"]:
        warnings.append("Queda visible otro número que contiene un dato oculto; por ejemplo, el RUC de una persona incluye su DNI.")
    if summary["lost_neighbours"]:
        warnings.append(f"También se ocultó texto pegado a un dato. Páginas: {', '.join(map(str, summary['lost_neighbours']))}.")
    warnings.extend(_notices(analysis))
    warnings.append("Revisa la copia antes de compartirla: la búsqueda automática puede pasar por alto algún dato.")
    return [output], {"privacy": summary, "warnings": warnings, **details}


def _deliver(clean: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(f".{output.stem}-{os.getpid()}.part")
    try:
        shutil.copyfile(clean, partial)
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)


# ------------------------------------------------------------- Outside the visible page

_STRING = re.compile(rb"\((?:[^\\()]|\\.|\((?:[^\\()]|\\.|\((?:[^\\()]|\\.)*\))*\))*\)|(?<!<)<[0-9A-Fa-f\s]*>(?!>)", re.DOTALL)
_SPOKEN = re.compile(rb"/(?:ActualText|Alt|E)\s*(" + _STRING.pattern + rb")", re.DOTALL)
_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"\n": b"", b"\r": b""}


def _decode(token: bytes) -> str:
    """The text of a PDF string, whichever way it is written."""
    if token[:1] == b"<":
        digits = re.sub(rb"\s", b"", token[1:-1])
        data = bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode("ascii"))
    else:
        data = re.sub(rb"\\([0-7]{1,3}|\r\n|.)", lambda found: bytes([int(found[1], 8) & 255]) if found[1].isdigit() and found[1] < b"8" else _ESCAPES.get(found[1], found[1]), token[1:-1], flags=re.DOTALL)
    if data[:2] in (b"\xfe\xff", b"\xff\xfe"):
        return data.decode("utf-16", "ignore")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _strings(source: bytes) -> Iterator[str]:
    for found in _STRING.finditer(source):
        text = _decode(found[0])
        if text:
            yield text
            if "%" in text:
                yield unquote(text)


def _leaks(texts: Iterable[str], needles: Needles) -> bool:
    joined = "\n\n".join(texts)
    return bool(joined and needles) and SearchableText(joined).contains_any(needles)


def _covered(found: re.Match[bytes], values: list[Value], needles: Needles) -> bytes:
    text = _decode(found[0])
    if not _leaks([text, unquote(text)], needles):
        return found[0]
    clean = cover(text, values)
    if clean == text:  # Only readable once its %20 and the like are decoded.
        clean = ""
    return fitz.get_pdf_str(clean).encode("latin-1")


def _clean_document(document: fitz.Document, values: list[Value], loose: list[Finding]) -> None:
    """Take the values out of everything a page does not show: properties, bookmarks, fields, notes, links and descriptions."""
    needles = Needles(values)
    pdf_signature.remove_signatures(document)
    for name in list(document.embfile_names()):
        document.embfile_del(name)

    def chosen(place: str, page: int, area: Any) -> bool:
        area = fitz.Rect(area)
        return any(item.place == place and item.page == page and max(abs(left - right) for left, right in zip(item.boxes[0], area)) < 1 for item in loose)

    for page in document:
        doomed = []
        for annot in page.annots() or []:
            texts = [str(value or "").replace("\r", "\n") for value in annot.info.values()]
            if annot.type[1] == "FileAttachment" or chosen("note", page.number, annot.rect) or _leaks(texts, needles):
                doomed.append(annot.xref)
        for xref in doomed:
            if xref in [annot.xref for annot in page.annots() or []]:  # A note goes with its replies.
                page.delete_annot(page.load_annot(xref))
        for link in page.get_links():
            if link.get("uri") and (chosen("link", page.number, link["from"]) or _leaks([unquote(link["uri"])], needles)):
                page.delete_link(link)
        # Thumbnails and private data of other programs show the page as it was.
        for key in ("Thumb", "PieceInfo"):
            if document.xref_get_key(page.xref, key)[0] != "null":
                document.xref_set_key(page.xref, key, "null")
    catalog = document.pdf_catalog()
    for key in ("PieceInfo", "Metadata"):
        if document.xref_get_key(catalog, key)[0] != "null":
            document.xref_set_key(catalog, key, "null")
    if document.xref_get_key(catalog, "AcroForm/XFA")[0] != "null":
        kind, form = document.xref_get_key(catalog, "AcroForm")
        document.xref_set_key(int(form.split()[0]) if kind == "xref" else catalog, "XFA" if kind == "xref" else "AcroForm/XFA", "null")
    names = {item.identifier.split("-")[2]: item.value for item in loose if item.place == "document"}
    metadata = dict(document.metadata or {})
    changed = {name: cover(str(metadata.get(name) or ""), [*values, *([names[name]] if name in names else [])]) for name in ("title", "author", "subject", "keywords", "creator", "producer")}
    if any(changed[name] != str(metadata.get(name) or "") for name in changed):
        document.set_metadata({**{key: value for key, value in metadata.items() if key not in {"format", "encryption"}}, **changed})
    for index, (_level, title, _page) in enumerate(document.get_toc(simple=True)):
        if f"b{index}" in names:
            document.set_toc_item(index, title=cover(title, [names[f"b{index}"]]))
    if not values:
        return

    for xref in range(1, document.xref_length()):
        try:
            source = document.xref_object(xref, compressed=True)
        except Exception:  # noqa: BLE001 - free entries have no object
            continue
        raw = source.encode("utf-8", "surrogateescape")
        if (b"(" in raw or b"<" in raw) and _leaks(_strings(raw), needles):
            data = document.xref_stream_raw(xref) if document.xref_is_stream(xref) else None
            document.update_object(xref, _STRING.sub(lambda found: _covered(found, values, needles), raw).decode("utf-8", "surrogateescape"))
            if data is not None and not document.xref_is_stream(xref):
                raise RuntimeError("No se pudo limpiar un objeto interno del PDF. No se creó la copia.")
        if document.xref_is_stream(xref) and "/Image" not in source:
            data = document.xref_stream(xref) or b""
            if _SPOKEN.search(data):
                clean = _SPOKEN.sub(lambda found: found[0].replace(found[1], _STRING.sub(lambda inner: _covered(inner, values, needles), found[1])), data)
                if clean != data:
                    document.update_stream(xref, clean)


def _failure(page: int | None = None) -> RuntimeError:
    where = f" en la página {page + 1}" if page is not None else ""
    return RuntimeError(f"No se pudo quitar por completo un dato confirmado{where}. No se creó la copia, para no entregar un archivo que parezca seguro sin serlo.")


def _verify(path: Path, analysis: Analysis, chosen: list[Finding], values: list[Value], params: dict[str, Any], token: Any, session_factory: Callable[[str], Any] | None) -> list[int]:
    """Read the copy again as anyone could. Returns the pages where some text next to a value was lost."""
    needles = Needles(values)
    by_page: dict[int, list[Finding]] = {}
    for item in chosen:
        if item.place in _MARKED:
            by_page.setdefault(item.page, []).append(item)
    lost = []
    with _open_whole(path) as document, _open_whole(analysis.path) as original:
        if document.page_count != analysis.page_count:
            raise RuntimeError("La copia no tiene las mismas páginas que el original. No se entregó.")
        for page in document:
            token.raise_if_cancelled()
            text = _NativeText(page)
            if _leaks([text.text], needles):
                raise _failure(page.number)
            extra = [str(widget.field_value or "") for widget in page.widgets() or []]
            extra += [str(value or "") for annot in page.annots() or [] for value in annot.info.values()]
            extra += [unquote(str(link.get("uri") or "")) for link in page.get_links()]
            if _leaks(extra, needles):
                raise _failure(page.number)
            hidden = [box for item in by_page.get(page.number, []) for box in item.boxes]
            if not hidden:
                continue
            if _letters(text, hidden)[1]:
                raise _failure(page.number)
            # Notes are deleted whole, so what they said is not a loss.
            gone = hidden + [box for item in chosen if item.page == page.number and item.place == "note" for box in item.boxes]
            if _letters(text, gone)[0] < _letters(_NativeText(original[page.number]), gone)[0]:
                lost.append(page.number + 1)
        texts = [str(value or "") for value in (document.metadata or {}).values()] + [str(entry[1]) for entry in document.get_toc()] + [document.get_xml_metadata() or ""]
        if _leaks(texts, needles) or document.embfile_count():
            raise _failure()
        for xref in range(1, document.xref_length()):
            try:
                source = document.xref_object(xref, compressed=True)
            except Exception:  # noqa: BLE001 - free entries have no object
                continue
            raw = source.encode("utf-8", "surrogateescape")
            if (b"(" in raw or b"<" in raw) and _leaks(_strings(raw), needles):
                raise _failure()
            if document.xref_is_stream(xref) and "/Image" not in source:
                found = [_decode(match[1]) for match in _SPOKEN.finditer(document.xref_stream(xref) or b"")]
                if found and _leaks(found, needles):
                    raise _failure()
        _verify_pictures(document, analysis, by_page, needles, params, token, session_factory)
    return lost


def _letters(text: _PageText, areas: list[fitz.Rect]) -> tuple[int, int]:
    """Letters outside the hidden areas, and letters with their centre in one of them."""
    outside = inside = 0
    blocks = text._characters or text._textpage.extractRAWDICT()["blocks"]  # type: ignore[attr-defined]
    for block in blocks:
        for line in block.get("lines", ()):
            box = fitz.Rect(line["bbox"])
            near = [area for area in areas if area.intersects(box)]
            for span in line["spans"]:
                if not near:
                    outside += sum(not character["c"].isspace() for character in span["chars"])
                    continue
                for character in span["chars"]:
                    if not character["c"].isspace():
                        x0, y0, x1, y1 = character["bbox"]
                        if any(area.x0 < (x0 + x1) / 2 < area.x1 and area.y0 < (y0 + y1) / 2 < area.y1 for area in near):
                            inside += 1
                        else:
                            outside += 1
    return outside, inside


def _verify_pictures(document: fitz.Document, analysis: Analysis, by_page: dict[int, list[Finding]], needles: Needles, params: dict[str, Any], token: Any, session_factory: Callable[[str], Any] | None) -> None:
    """Read the censored scans once more: the value must not be in the picture either."""
    pages = [number for number in analysis.scanned if any(item.place in {"scan", "text"} for item in by_page.get(number, []))]
    if not pages:
        return
    with (session_factory or OcrSession)(str(params.get("ocr_language") or "auto")) as session:
        for number in pages:
            token.raise_if_cancelled()
            page = document[number]
            zoom = _zoom(page, session.max_dimension)
            if _leaks([_ScannedText(page, _read_page(page, session, zoom), zoom).text], needles):
                raise _failure(number)
