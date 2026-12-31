"""Contrato JSON compartido entre el motor Python y futuras interfaces."""

from pathlib import Path
from typing import Any, Iterable, Mapping

from ..core.operation_registry import OperationRegistry
from ..processors.video_converter import AUDIO_OUTPUT_CODECS, VideoConverter
from ..processors.video_downloader import VideoDownloader


PROTOCOL_VERSION = 1


def operation_payload(definition) -> dict[str, Any]:
    """Convierte una definición de dominio en datos serializables."""
    payload = {
        "operation_id": definition.operation_id,
        "label": definition.label,
        "category": definition.category,
        "description": definition.description,
        "extensions": sorted(definition.extensions),
        "min_files": definition.min_files,
        "max_files": definition.max_files,
        "parameters": list(definition.parameters),
        "dependency_hint": definition.dependency_hint,
        "execution_mode": definition.execution_mode,
        "batch_mode": definition.batch_mode,
        "review": definition.review,
    }
    if definition.operation_id == "youtube_download":
        payload["output_formats"] = [*VideoDownloader.VIDEO_FORMATS, *AUDIO_OUTPUT_CODECS]
        payload["accepts_multiple_urls"] = True
    elif definition.operation_id == "convert_video":
        payload["output_formats"] = [*sorted(VideoConverter.OUTPUT_CONTAINERS), *AUDIO_OUTPUT_CODECS]
    return payload


def list_tools() -> list[dict[str, Any]]:
    """Devuelve el catálogo completo para la UI."""
    return [operation_payload(definition) for definition in OperationRegistry.all() if not definition.agent_only]


def list_image_formats() -> list[dict[str, str]]:
    """Expone todos los formatos de salida detectados por Pillow."""
    from ..processors.image_processor import ImageProcessor

    return ImageProcessor.get_supported_output_formats()


def validate_files(
    operation_id: str,
    input_files: Iterable[str | Path],
    check_exists: bool = True,
) -> dict[str, Any]:
    """Valida compatibilidad, cantidad y existencia antes de ejecutar."""
    try:
        definition = OperationRegistry.get(operation_id)
    except KeyError:
        return {"valid": False, "reason": f"Operación desconocida: {operation_id}"}

    paths = [Path(file) for file in input_files]
    if not definition.supports(paths):
        return {
            "valid": False,
            "reason": f"Los archivos no son compatibles con «{definition.label}».",
            "operation": operation_payload(definition),
        }

    if check_exists:
        missing = [path for path in paths if not path.exists()]
        if missing:
            return {
                "valid": False,
                "reason": f"No se encontró el archivo: {missing[0]}",
                "operation": operation_payload(definition),
            }

    return {
        "valid": True,
        "operation": operation_payload(definition),
        "files": [str(path) for path in paths],
    }


def response(request_id: str, **payload: Any) -> dict[str, Any]:
    """Construye una respuesta con versión y correlación."""
    return {"protocol_version": PROTOCOL_VERSION, "id": request_id, **payload}


def request_id(payload: Mapping[str, Any]) -> str:
    """Obtiene un id estable para correlacionar solicitudes y eventos."""
    value = payload.get("id")
    return str(value) if value is not None else "anonymous"
