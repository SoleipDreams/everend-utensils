"""Expansión de carpetas y patrones a listas de archivos, compartida por la app, MCP y CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Optional


MAX_FILES = 2000


def expand_paths(
    paths: Iterable[str | Path],
    extensions: Optional[Iterable[str]] = None,
    recursive: bool = True,
    pattern: str = "*",
    limit: int = MAX_FILES,
) -> dict[str, Any]:
    """Convierte archivos y carpetas en una lista de archivos sin duplicados.

    Los archivos indicados de forma explícita se conservan siempre. Los que se
    descubren dentro de una carpeta se filtran por extensión y patrón, y se
    omiten los ocultos. Lanza FileNotFoundError si una ruta no existe.
    """
    allowed = {extension.lower() for extension in extensions} if extensions else None
    files: dict[Path, None] = {}
    skipped = 0
    truncated = False
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            found = sorted(
                (item for item in (path.rglob(pattern) if recursive else path.glob(pattern)) if item.is_file()),
                key=lambda item: str(item).casefold(),
            )
            for item in found:
                hidden = any(part.startswith((".", "~$")) for part in item.relative_to(path).parts)
                if hidden or (allowed is not None and item.suffix.lower() not in allowed):
                    skipped += 1
                elif len(files) >= limit and item not in files:
                    truncated = True
                else:
                    files[item] = None
        elif path.is_file():
            files[path] = None
        else:
            raise FileNotFoundError(f"No se encontró la ruta: {path}")
    return {"files": list(files), "skipped": skipped, "truncated": truncated}


def describe_file(path: Path) -> dict[str, Any]:
    return {"path": str(path), "name": path.name, "size_bytes": path.stat().st_size, "extension": path.suffix.lower()}
