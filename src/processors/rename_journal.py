"""Cambio de nombre de los originales, con un registro para deshacerlo aunque la aplicación se haya cerrado.

Solo lo usa la aplicación, cuando la persona lo pide de forma expresa. No es una operación del catálogo:
ni MCP ni la línea de comandos pueden llegar aquí.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .rename_by_content import split_name
from ..utils.config import Config
from ..utils.safe_names import rename_new


_KEPT = 20


class RenameJournal:
    def __init__(self, folder: Optional[Path] = None) -> None:
        self.folder = folder or Config.get_cache_folder() / "renames"

    # ------------------------------------------------------------ Renombrar
    def check(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Qué pasaría con cada archivo, sin cambiar nada."""
        result, targets, sources = [], set(), set()
        for item in items:
            source = Path(str(item.get("path") or ""))
            entry: dict[str, Any] = {"path": str(source), "from": source.name, "to": source.name, "target": None, "problem": None}
            result.append(entry)
            try:
                _, name = split_name(str(item.get("name") or ""), source.suffix)
            except ValueError as exc:
                entry["problem"] = {"code": "invalid", "message": str(exc)}
                continue
            target = source.with_name(name + source.suffix)
            entry.update(to=target.name, target=str(target))
            key = str(target).casefold()
            if not source.is_absolute() or source.suffix.lower() != ".pdf" or not source.is_file() or str(source).casefold() in sources:
                entry["problem"] = {"code": "missing", "message": "El archivo ya no está en su lugar."}
            elif target.name == source.name:
                entry["problem"] = {"code": "same", "message": "Ya tiene ese nombre."}
            elif key in targets or target.exists() and not (os.path.samefile(source, target) and source.name.casefold() == target.name.casefold()):
                entry["problem"] = {"code": "taken", "message": "Ya hay un archivo con ese nombre en la carpeta."}
            sources.add(str(source).casefold())
            targets.add(key)
        return result

    def apply(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        checked = self.check(items)
        pending = [entry for entry in checked if entry["problem"] is None]
        record: dict[str, Any] = {"id": uuid.uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "items": []}
        for entry in pending:
            status = Path(entry["path"]).stat()
            record["items"].append({"from": entry["path"], "to": entry["target"], "size": status.st_size, "modified": status.st_mtime_ns})
        if not pending:
            return {"rename_id": None, "items": checked, "renamed": 0}
        # Se escribe antes de cambiar nada: si el equipo se apaga a la mitad, también se puede deshacer.
        self._save(record)
        for entry in pending:
            try:
                rename_new(Path(entry["path"]), Path(entry["target"]))
            except OSError as exc:
                entry["problem"] = _problem(exc)
        done = {entry["path"] for entry in pending if entry["problem"] is None}
        record["items"] = [item for item in record["items"] if item["from"] in done]
        self._save(record) if done else self._forget(record["id"])
        self._trim()
        return {"rename_id": record["id"] if done else None, "items": checked, "renamed": len(done)}

    # ------------------------------------------------------------- Deshacer
    def undo(self, identifier: str) -> dict[str, Any]:
        """Devuelve cada nombre. Lo que cambió, falta o tiene el nombre ocupado se queda como está y se explica."""
        record = self._load(identifier)
        if record is None:
            raise ValueError("Ese cambio de nombres ya no se puede deshacer.")
        result, left = [], []
        for item in reversed(record["items"]):
            current, original = Path(item["to"]), Path(item["from"])
            entry: dict[str, Any] = {"path": item["to"], "from": current.name, "to": original.name, "target": item["from"], "problem": None}
            result.append(entry)
            try:
                if not current.is_file():
                    if original.is_file() and _same(original, item):
                        continue  # El equipo se detuvo antes de cambiarlo, o la persona ya lo devolvió a mano.
                    entry["problem"] = {"code": "missing", "message": "El archivo ya no está en su lugar."}
                elif not _same(current, item):
                    entry["problem"] = {"code": "changed", "message": "El archivo cambió después de renombrarlo."}
                else:
                    rename_new(current, original)
            except OSError as exc:
                entry["problem"] = _problem(exc)
            if entry["problem"]:
                left.insert(0, item)
        if left:
            self._save({**record, "items": left})
        else:
            self._forget(record["id"])
        return {"rename_id": record["id"] if left else None, "items": result, "restored": sum(entry["problem"] is None for entry in result)}

    def list(self) -> list[dict[str, Any]]:
        """Cambios que todavía se pueden deshacer, del más reciente al más antiguo."""
        records = [record for path in self.folder.glob("*.json") if (record := self._load(path.stem))] if self.folder.is_dir() else []
        return [
            {"rename_id": record["id"], "created_at": record["created_at"], "count": len(record["items"]), "folder": str(Path(record["items"][0]["to"]).parent)}
            for record in sorted(records, key=lambda record: record["created_at"], reverse=True)
        ]

    # ------------------------------------------------------------- Registro
    def _path(self, identifier: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", identifier):
            raise ValueError("Ese cambio de nombres no existe.")
        return self.folder / f"{identifier}.json"

    def _save(self, record: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._path(record["id"])
        temporary = path.with_suffix(".tmp")
        with open(temporary, "w", encoding="utf-8") as output:
            json.dump(record, output, ensure_ascii=False)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)

    def _load(self, identifier: str) -> Optional[dict[str, Any]]:
        try:
            record = json.loads(self._path(identifier).read_text(encoding="utf-8"))
            return record if record["id"] == identifier and record["created_at"] and all({"from", "to", "size", "modified"} <= set(item) for item in record["items"]) and record["items"] else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _forget(self, identifier: str) -> None:
        self._path(identifier).unlink(missing_ok=True)

    def _trim(self) -> None:
        for entry in self.list()[_KEPT:]:
            self._forget(entry["rename_id"])


def _same(path: Path, item: dict[str, Any]) -> bool:
    status = path.stat()
    return status.st_size == item["size"] and status.st_mtime_ns == item["modified"]


def _problem(error: OSError) -> dict[str, str]:
    if isinstance(error, FileExistsError):
        return {"code": "taken", "message": "Ya hay un archivo con ese nombre en la carpeta."}
    if isinstance(error, PermissionError):
        return {"code": "busy", "message": "Otro programa lo tiene abierto o no hay permiso para cambiarlo."}
    if isinstance(error, FileNotFoundError):
        return {"code": "missing", "message": "El archivo ya no está en su lugar."}
    return {"code": "failed", "message": f"No se pudo cambiar el nombre: {error.strerror or 'error del sistema'}."}
