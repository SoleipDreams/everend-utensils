"""Propuestas de las herramientas que primero muestran lo que harían y solo aplican lo que se confirma."""

from pathlib import Path
from typing import Any, Callable, Optional

from .models import CancellationToken, ProgressCallback
from .operation_registry import OperationRegistry
from ..processors.pdf_privacy import plan_personal_data


Planner = Callable[[list[Path], dict[str, Any], ProgressCallback, CancellationToken], dict[str, Any]]


def _planners() -> dict[str, Planner]:
    """Una entrada por cada operación declarada con ``review=True``."""
    from ..processors.photo_scan import plan_scan
    from ..processors.pdf_series import plan_series
    from ..processors.rename_by_content import plan_rename

    return {
        "fill_series": plan_series,
        "rename_by_content": plan_rename,
        "redact_personal_data": plan_personal_data,
        "scan_photos": plan_scan,
    }


def plan_operation(
    operation_id: str,
    files: list[Path],
    params: dict[str, Any],
    progress_callback: Optional[ProgressCallback] = None,
    cancellation_token: Optional[CancellationToken] = None,
) -> dict[str, Any]:
    """Analiza los archivos y devuelve la propuesta. Nunca crea ni cambia archivos, ni queda en el historial."""
    definition = OperationRegistry.get(operation_id)
    planner = _planners().get(operation_id)
    if planner is None:
        raise ValueError(f"La operación «{definition.label}» no tiene una propuesta que revisar.")
    if not definition.supports(files):
        raise ValueError(f"Los archivos seleccionados no son compatibles con «{definition.label}».")
    missing = [path for path in files if not path.exists()]
    if missing:
        raise FileNotFoundError(f"No se encontró el archivo: {missing[0]}")
    token = cancellation_token or CancellationToken()
    plan = planner(files, params, progress_callback or (lambda _value: None), token)
    token.raise_if_cancelled()
    return plan
