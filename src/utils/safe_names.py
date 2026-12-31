"""Nombres de archivo que salen de datos: válidos en Windows, macOS y Linux, sin repetirse ni reemplazar nada."""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
from pathlib import Path
from typing import Callable, Iterable, Mapping


MAX_NAME = 120
_FORBIDDEN = re.compile(r'[<>:"/\\|?*]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)(\..*)?$", re.IGNORECASE)
_PIECE = re.compile(r"\{\s*([^{}]+?)\s*\}")


def plain(text: object) -> str:
    """Para comparar nombres: sin mayúsculas, acentos, espacios ni signos."""
    decomposed = unicodedata.normalize("NFKD", str(text)).casefold()
    return "".join(character for character in decomposed if character.isalnum())


def safe_name(text: object, limit: int = MAX_NAME) -> str:
    """Nombre sin extensión que cualquier sistema admite, o una cadena vacía si no queda nada."""
    value = unicodedata.normalize("NFC", str(text))
    # Las categorías C incluyen saltos de línea y marcas invisibles que pueden disfrazar una extensión.
    value = "".join(" " if character.isspace() else "" if unicodedata.category(character)[0] == "C" else character for character in value)
    value = _FORBIDDEN.sub("-", value)
    value = " ".join(value.split()).strip(" .")
    while len(value.encode("utf-8")) > 2 * limit or len(value) > limit:
        value = value[:-1].rstrip(" .")
    return f"_{value}" if _RESERVED.match(value) else value


def fill_pattern(pattern: str, values: Mapping[str, str]) -> str:
    """Cambia cada {pieza} por su valor y recoge los separadores que quedan sueltos si alguno está vacío."""
    known = {plain(key): value for key, value in values.items()}
    empty = False

    def replace(match: re.Match[str]) -> str:
        nonlocal empty
        value = str(known[plain(match[1])] or "").strip()
        empty = empty or not value
        return value or "\0"

    text = _PIECE.sub(replace, pattern)
    if empty:
        text = re.sub(r"[(\[]\s*\0\s*[)\]]", "\0", text)
        text = re.sub(r"\s*[-_,·]?\s*\0(?=\s*[-_,·]|\s|$)", "", text).replace("\0", "")
        text = re.sub(r"^\s*[-_,·]+\s*|\s*[-_,·]+\s*$", "", text)
    return text


def check_pattern(pattern: object, pieces: Iterable[str]) -> str:
    text = str(pattern or "").strip()
    names = list(pieces)
    known = {plain(name) for name in names}
    unknown = next((match[1] for match in _PIECE.finditer(text) if plain(match[1]) not in known), None)
    if unknown is not None:
        raise ValueError(f"El nombre usa «{{{unknown}}}», que no existe. Puedes usar: {', '.join('{' + name + '}' for name in names)}.")
    if not safe_name(_PIECE.sub("x", text)) or "{" in _PIECE.sub("", text) or "}" in _PIECE.sub("", text):
        raise ValueError("Escribe un nombre para los archivos, por ejemplo «Constancia {nombre}».")
    return text


def unique_name(name: str, taken: set[str], exists: Callable[[str], bool] = lambda _name: False) -> str:
    """Añade (2), (3)… si el nombre ya está en uso. Windows y macOS no distinguen mayúsculas."""
    candidate, index = name, 2
    while unicodedata.normalize("NFC", candidate).casefold() in taken or exists(candidate):
        candidate = f"{name} ({index})"
        index += 1
    taken.add(unicodedata.normalize("NFC", candidate).casefold())
    return candidate


def copy_new(source: Path, folder: Path, name: str, suffix: str) -> Path:
    """Copia con un nombre libre. Abrir en modo exclusivo evita reemplazar un archivo creado a la vez."""
    folder.mkdir(parents=True, exist_ok=True)
    index = 1
    while True:
        target = folder / f"{name}{f' ({index})' if index > 1 else ''}{suffix}"
        try:
            output = open(target, "xb")
        except FileExistsError:
            index += 1
            continue
        try:
            with output, open(source, "rb") as content:
                shutil.copyfileobj(content, output, 1024 * 1024)
            shutil.copystat(source, target)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return target


def rename_new(source: Path, target: Path) -> None:
    """Cambia el nombre y falla con FileExistsError si el destino existe, en lugar de reemplazarlo."""
    if target.exists() and os.path.samefile(source, target) and source.name.casefold() == target.name.casefold():
        os.rename(source, target)  # Solo cambian mayúsculas o acentos en un disco que no los distingue.
    elif os.name == "nt":
        os.rename(source, target)
    else:
        # os.rename reemplaza el destino en estos sistemas; un enlace nuevo no puede hacerlo.
        os.link(source, target, follow_symlinks=False)
        os.unlink(source)
