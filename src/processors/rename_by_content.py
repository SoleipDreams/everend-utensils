"""Ordenar y renombrar: propone nombres para los PDF según su contenido y crea copias con el nombre nuevo."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable, Optional

from .document_facts import Fact, Facts, OcrReader, read_facts
from ..utils.safe_names import check_pattern, copy_new, fill_pattern, safe_name, unique_name


PIECES = ("fecha", "tipo", "numero", "emisor", "original")
_ALIASES = {"fecha": "date", "tipo": "type", "numero": "number", "emisor": "issuer", "original": "original"}
DEFAULT_PATTERN = "{fecha} {tipo} {numero} {emisor}"
FOLDERS = ("none", "year", "issuer")
NOTES = {
    "protected": "Tiene contraseña y no se pudo leer.",
    "no_text": "No se encontró texto.",
    "ocr_unavailable": "Está escaneado y este equipo no tiene reconocimiento de texto disponible.",
    "ambiguous_date": "La fecha se puede leer de dos maneras y no se usó.",
    "not_enough": "No hay datos seguros suficientes, así que se propone conservar el nombre.",
}
# Solo en memoria: cambiar el patrón no obliga a leer otra vez cada documento.
_cache: dict[tuple[str, int, int], Facts] = {}


def facts_of(path: Path, ocr: OcrReader, token: Any = None) -> Facts:
    status = path.stat()
    key = (str(path), status.st_size, status.st_mtime_ns)
    if key not in _cache:
        facts = read_facts(path, ocr, token)
        if "ocr_unavailable" in facts.notes:
            return facts
        if len(_cache) >= 2000:
            _cache.clear()
        _cache[key] = facts
    return _cache[key]


def settings(params: dict[str, Any]) -> tuple[str, str]:
    """Patrón y forma de ordenar en carpetas, comprobados."""
    pattern = check_pattern(params.get("name_pattern") or DEFAULT_PATTERN, [*PIECES, *(alias for name, alias in _ALIASES.items() if alias != name)])
    folders = str(params.get("folders") or "none")
    if folders not in FOLDERS:
        raise ValueError(f"«folders» admite: {', '.join(FOLDERS)}.")
    return pattern, folders


def propose(path: Path, facts: Facts, pattern: str, folders: str) -> tuple[str, str, bool]:
    """Nombre sin extensión, subcarpeta y si se conserva el nombre original."""
    values = {"fecha": facts.reliable("date"), "tipo": facts.reliable("type"), "numero": facts.reliable("number"),
              "emisor": facts.reliable("issuer") or (f"RUC {facts.ruc.value}" if facts.reliable("ruc") else "")}
    folder = {"year": values["fecha"][:4] or "Sin fecha", "issuer": safe_name(values["emisor"], 60) or "Sin emisor"}.get(folders, "")
    if sum(map(bool, values.values())) < 2:
        return safe_name(path.stem) or "documento", folder, True
    values["original"] = path.stem
    name = safe_name(fill_pattern(pattern, {**values, **{alias: values[key] for key, alias in _ALIASES.items()}}))
    return (name, folder, False) if name else (safe_name(path.stem) or "documento", folder, True)


def plan_rename(files: list[Path], params: dict[str, Any], report: Callable[[int], None], token: Any) -> dict[str, Any]:
    pattern, folders = settings(params)
    private = bool(params.get("preview_only"))  # Esta propuesta sí se guarda en el historial.
    taken: dict[str, set[str]] = {}
    items = []
    with OcrReader(str(params.get("ocr_language") or "auto")) as ocr:
        for position, path in enumerate(files):
            token.raise_if_cancelled()
            entry: dict[str, Any] = {"path": str(path), "original": path.name, "error": None}
            try:
                facts = facts_of(path, ocr, token)
                name, folder, keep = propose(path, facts, pattern, folders)
            except Exception as exc:  # noqa: BLE001 - los demás documentos continúan
                token.raise_if_cancelled()
                items.append({**entry, "name": path.stem, "folder": "", "keep": True, "error": str(exc), "facts": {}, "source": "none", "notes": []})
                report(int(100 * (position + 1) / len(files)))
                continue
            name = unique_name(name, taken.setdefault(folder.casefold(), set()))
            codes = [*facts.notes, *(["not_enough"] if keep and facts.source != "none" else [])]
            items.append({**entry, "name": name, "folder": folder, "keep": keep, "facts": _describe(facts, private), "source": facts.source,
                          "notes": [{"code": code, "message": NOTES[code]} for code in codes]})
            report(int(100 * (position + 1) / len(files)))
    plan: dict[str, Any] = {"items": items, "name_pattern": pattern, "folders": folders, "recognized": sum(not item["keep"] for item in items)}
    if private:
        plan["next_step"] = "Muestra a la persona los nombres propuestos. Para cambiar alguno usa names, y skip para dejar archivos fuera. Los datos con confidence low no se usan en el nombre."
    return plan


def _describe(facts: Facts, private: bool) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": facts.kind}
    for name in ("type", "date", "number", "issuer", "ruc"):
        fact: Optional[Fact] = getattr(facts, name)
        if fact:
            # Lo dudoso no llega al nombre del archivo, así que tampoco tiene por qué quedar en el historial.
            hidden = private and name != "type" and (fact.confidence == "low" or name == "ruc")
            result[name] = {"confidence": fact.confidence, **({} if hidden else {"value": fact.value})}
    return result


# ------------------------------------------------------------------ Aplicar
def _find(files: list[Path], reference: str) -> Path:
    wanted = {str(Path(reference)).casefold(), os.path.realpath(reference).casefold()} if Path(reference).is_absolute() else set()
    exact = [path for path in files if wanted & {str(path).casefold(), os.path.realpath(path).casefold()}]
    named = exact or [path for path in files if path.name.casefold() == reference.casefold()]
    if not named:
        raise ValueError(f"«{reference}» no está entre los archivos indicados.")
    if len(named) > 1:
        raise ValueError(f"Hay varios archivos llamados «{reference}». Indica su ruta completa.")
    return named[0]


def split_name(value: str, suffix: str) -> tuple[str, str]:
    """«2024/Factura 1.pdf» da la carpeta y el nombre, ya seguros. Solo admite una subcarpeta."""
    parts = [safe_name(part) for part in re.split(r"[\\/]", value.strip())]
    if parts[-1].casefold().endswith(suffix.casefold()):
        parts[-1] = safe_name(parts[-1][:-len(suffix)])
    if len(parts) > 2 or not all(parts):
        raise ValueError("Escribe un nombre válido para cada archivo. Admite una subcarpeta, por ejemplo «2024/Factura 1».")
    return (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0])


def check_rename(files: list[Path], params: dict[str, Any]) -> None:
    """Detecta un ajuste equivocado antes de copiar el primer archivo."""
    settings(params)
    names, skip = params.get("names") or {}, params.get("skip") or []
    if not isinstance(names, dict) or not all(isinstance(value, str) for value in names.values()):
        raise ValueError("«names» debe ser un objeto con cada archivo y su nombre nuevo.")
    for reference, value in names.items():
        split_name(value, _find(files, reference).suffix)
    for reference in skip:
        _find(files, str(reference))
    if len({_find(files, str(reference)) for reference in skip}) == len(files):
        raise ValueError("Elige al menos un archivo.")


def copy_renamed(source: Path, files: list[Path], params: dict[str, Any], folder: Path, token: Any) -> tuple[list[Path], dict[str, Any]]:
    if any(_find(files, str(reference)) == source for reference in params.get("skip") or []):
        return [], {"note": "No se copió, como se pidió."}
    chosen = next((value for reference, value in (params.get("names") or {}).items() if _find(files, reference) == source), None)
    details: dict[str, Any] = {}
    if chosen is not None:
        subfolder, name = split_name(chosen, source.suffix)
    else:
        pattern, folders = settings(params)
        with OcrReader(str(params.get("ocr_language") or "auto")) as ocr:
            facts = facts_of(source, ocr, token)
        name, subfolder, keep = propose(source, facts, pattern, folders)
        if keep:
            details["note"] = " ".join(NOTES[code] for code in [*facts.notes, "not_enough"])
    target = folder / subfolder if subfolder else folder
    return [copy_new(source, target, safe_name(name, max(20, min(120, 245 - len(str(target))))), source.suffix.lower())], details
