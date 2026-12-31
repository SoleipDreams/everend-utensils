"""Fonts for the PDF text editor.

Edited text is written with the font object that the document already contains. What each of its
codes means and how wide it is comes from MuPDF itself, by drawing every code on a scratch page.
That way embedded subsets, CFF, Type 1 and Type 3 fonts work alike, whether or not the font program
has a usable character table. Only the letters that a font does not contain come from another one.
"""

from __future__ import annotations

import io
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - compatibility with older PyMuPDF
    import fitz  # type: ignore[no-redef]


LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"}
# Characters that look the same and that fonts often store under a single code.
_EQUIVALENTS = {" ": "\u00a0", "\u00a0": " ", "-": "\u2010\u2011\u00ad", "\u2010": "-", "\u2011": "-\u2010", "\u00ad": "-"}


def page_number(page: fitz.Page) -> int:
    """Number to show for a page, from 1. A preview holds a single page and knows how many come before it."""
    return getattr(page.parent, "pages_before", 0) + page.number + 1


@dataclass
class Face:
    """A font that can write text: the bytes that draw each character and their width for size 1."""

    label: str
    xref: int = 0
    codes: dict[str, tuple[bytes, float]] = field(default_factory=dict)
    resource: str = ""  # Name in the page resources, when the page already has one for it.

    def find(self, character: str) -> tuple[bytes, float] | None:
        entry = self.codes.get(character)
        if entry is None:
            entry = next((self.codes[other] for other in _EQUIVALENTS.get(character, "") if other in self.codes), None)
        return entry


def plain_font_name(name: str) -> str:
    """Comparable name, without subset prefix, separators or suffixes that do not identify the face."""
    name = name.split("+", 1)[-1]
    name = re.sub(r"(PSMT|PS|MT)(?=$|[-,])", "", name)
    name = re.sub(r"(?<=[-,])(Bold|BoldItalic|Italic)MT$", r"\1", name)
    key = "".join(character for character in name.casefold() if character.isalnum())
    return key.replace("oblique", "italic").replace("regular", "")


def _candidate_codes(document: fitz.Document, xref: int) -> tuple[list[int], int]:
    """Codes that the font may use and how many bytes each one takes."""
    if document.xref_get_key(xref, "Subtype")[1] != "/Type0":
        return list(range(256)), 1
    encoding_kind, encoding = document.xref_get_key(xref, "Encoding")
    if encoding_kind == "name" and not re.search(r"Identity|UCS2|UTF16", encoding):
        # Codes of variable length cannot be told apart by trying them.
        raise ValueError("su codificación no es compatible")
    kind, value = document.xref_get_key(xref, "ToUnicode")
    codes: set[int] = set()
    if kind == "xref":
        text = (document.xref_stream(int(value.split()[0])) or b"").decode("latin-1")
        for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
            codes.update(int(source, 16) for source in re.findall(r"<([0-9a-fA-F]{4})>\s*<[^>]*>", block))
        for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
            for first, last in re.findall(r"<([0-9a-fA-F]{4})>\s*<([0-9a-fA-F]{4})>\s*(?:<[^>]*>|\[[^\]]*\])", block):
                codes.update(range(int(first, 16), int(last, 16) + 1))
    return (sorted(codes) if codes else list(range(65536))), 2


def _scratch_page(document: fitz.Document, xref: int, content: str, width: float, height: float) -> fitz.Page:
    page = document.new_page(width=width, height=height)
    document.xref_set_key(page.xref, "Resources", f"<</Font<</P {xref} 0 R>>>>")
    stream = document.get_new_xref()
    document.update_object(stream, "<<>>")
    document.update_stream(stream, content.encode("ascii"))
    document.xref_set_key(page.xref, "Contents", f"{stream} 0 R")
    return document.reload_page(page)


def probe_font(document: fitz.Document, xref: int) -> dict[str, tuple[bytes, float]]:
    """Text, bytes and width of every code of a font. `document` is a scratch copy and gets extra pages."""
    codes, length = _candidate_codes(document, xref)
    columns = 256
    # Each code is written twice, so the distance between both copies is its real advance.
    content = ["BT /P 1 Tf"]
    for position, code in enumerate(codes):
        content.append(f"1 0 0 1 {position % columns * 8 + 2} {position // columns * 4 + 2} Tm <{code:0{2 * length}X}{code:0{2 * length}X}> Tj")
    content.append("ET")
    height = (len(codes) // columns + 1) * 4 + 4
    page = _scratch_page(document, xref, "\n".join(content), columns * 8, height)
    # Type 3 fonts number their drawings from 0. In the others, 0 is the box of a missing letter.
    first_glyph = 0 if document.xref_get_key(xref, "Subtype")[1] == "/Type3" else 1
    cells: dict[int, list[tuple[int, int, float]]] = {}
    for span in page.get_texttrace():
        for unicode, glyph, origin, _ in span["chars"]:
            row = round((height - origin[1] - 2) / 4)
            cells.setdefault(row * columns + int(origin[0] // 8), []).append((unicode, glyph, origin[0]))
    document.delete_page(page.number)
    found: dict[str, tuple[bytes, float]] = {}
    for position, shown in sorted(cells.items()):
        half = len(shown) // 2
        if not half or len(shown) % 2 or position >= len(codes) or shown[0][1] < first_glyph:
            continue
        text = "".join(chr(entry[0]) for entry in shown[:half])
        if "\ufffd" in text or any(ord(character) < 32 for character in text):
            continue
        found.setdefault(text, (codes[position].to_bytes(length, "big"), shown[half][2] - shown[0][2]))
    return found


def blank_codes(document: fitz.Document, xref: int, codes: list[bytes]) -> set[bytes]:
    """Codes that draw nothing. Some subsets keep the table entry of glyphs whose outline they dropped."""
    content = ["BT /P 24 Tf"]
    for position, code in enumerate(codes):
        content.append(f"1 0 0 1 {position % 16 * 64 + 20} {position // 16 * 64 + 20} Tm <{code.hex()}> Tj")
    content.append("ET")
    height = (len(codes) // 16 + 1) * 64
    page = _scratch_page(document, xref, "\n".join(content), 16 * 64, height)
    pixmap = page.get_pixmap(colorspace=fitz.csGRAY, alpha=False)
    document.delete_page(page.number)
    samples, stride = pixmap.samples, pixmap.stride
    blank = set()
    for position, code in enumerate(codes):
        x, y = position % 16 * 64, height - (position // 16 + 1) * 64
        if all(samples[row * stride + x: row * stride + x + 64].count(255) == 64 for row in range(y, y + 64)):
            blank.add(code)
    return blank


def standard_font(name: str) -> fitz.Font | None:
    """Built-in equivalent of a standard PDF font, which documents usually reference without embedding it.

    Every viewer already draws these fonts with its own copy, so using one is not a substitution.
    """
    plain = re.sub(r"^[A-Z]{6}\+", "", name).lower().replace(" ", "")
    match = re.fullmatch(r"(helvetica|arial(?:mt)?|times(?:-roman|newroman(?:ps)?(?:mt)?)?|courier(?:new(?:ps)?(?:mt)?)?)[-,]?(bold)?(italic|oblique)?(?:mt)?", plain)
    if not match:
        return None
    family = {"h": ("helv", "hebo", "heit", "hebi"), "a": ("helv", "hebo", "heit", "hebi"),
              "t": ("tiro", "tibo", "tiit", "tibi"), "c": ("cour", "cobo", "coit", "cobi")}[plain[0]]
    return fitz.Font(family[int(bool(match[2])) + 2 * int(bool(match[3]))])


@lru_cache(maxsize=1)
def _installed_fonts() -> dict[str, Path]:
    """Fonts registered in Windows, by comparable name."""
    try:
        import winreg
    except ImportError:
        return {}
    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    fonts: dict[str, Path] = {}
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    title, value, _ = winreg.EnumValue(key, index)
                    path = folder / str(value)
                    if path.suffix.lower() in {".ttf", ".otf", ".ttc"} and path.is_file():
                        # A collection lists its fonts in order; only the first one is used.
                        name = re.sub(r"\s*\((TrueType|OpenType)\)$", "", title).split(" & ")[0]
                        fonts.setdefault(plain_font_name(name), path)
        except OSError:
            continue
    return fonts


def substitute_paths(name: str, bold: bool, italic: bool, serif: bool, mono: bool) -> list[Path]:
    """Installed fonts that can stand in for another one, best match first."""
    installed = _installed_fonts()
    key = plain_font_name(name)
    bold, italic = bold or bool(re.search("bold|black|heavy", key)), italic or "italic" in key
    family = re.sub(r"(semi|demi|extra)?bold|italic|roman$", "", key)
    suffix = ("bold" if bold else "") + ("italic" if italic else "")
    names = [key, family + suffix, "timesnewroman" + suffix if serif else "", "couriernew" + suffix if mono else "", "arial" + suffix]
    paths = [installed[item] for item in names if item and item in installed]
    style = ("Bold" if bold else "") + ("Oblique" if italic else "")
    paths.append(Path("/usr/share/fonts/truetype/dejavu") / f"DejaVuSans{'-' + style if style else ''}.ttf")
    return [path for path in dict.fromkeys(paths) if path.is_file()]


def subset_font(data: bytes, characters: str) -> bytes:
    """Keep only the letters that are written, so an edit does not add a whole font to the document."""
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont

        logging.getLogger("fontTools").setLevel(logging.ERROR)
        options = subset.Options(layout_features=[], notdef_outline=True, hinting=False)
        options.drop_tables = [*options.drop_tables, "GSUB", "GPOS", "GDEF", "DSIG", "kern", "MATH", "meta", "LTSH", "MERG"]
        font = TTFont(io.BytesIO(data), fontNumber=0)
        tool = subset.Subsetter(options)
        tool.populate(unicodes={ord(character) for character in characters} | {32})
        tool.subset(font)
        buffer = io.BytesIO()
        font.save(buffer)
        reduced = buffer.getvalue()
        check = fitz.Font(fontbuffer=reduced)
        if all(check.has_glyph(ord(character)) for character in characters):
            return reduced
    except Exception:  # noqa: BLE001 - a font that cannot be reduced is embedded whole
        pass
    return data


def font_catalog(page: fitz.Page) -> list[tuple[Any, ...]]:
    """(xref, comparable name, key that is the same in a copy of the page) for every font of a page."""
    seen: dict[tuple[str, str], int] = {}
    result = []
    for entry in page.get_fonts(full=True):
        key = (str(entry[4]), str(entry[3]))
        seen[key] = seen.get(key, 0) + 1
        result.append((int(entry[0]), plain_font_name(str(entry[3])), (*key, seen[key])))
    return result
