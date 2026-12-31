"""Servidor MCP local con herramientas derivadas del catálogo de operaciones."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from ..core.job_queue import JobManager, JobStore, recover_abandoned_jobs
from ..core.operation_registry import OperationRegistry
from ..processors.image_processor import ImageProcessor
from ..processors.pdf_edit_script import PDFEditScript, edits_schema, inspect_for_agent
from ..processors.pdf_processor import PDFProcessor
from ..processors.personal_data import CATEGORIES
from ..processors.rename_by_content import DEFAULT_PATTERN, FOLDERS
from ..processors.video_converter import AUDIO_OUTPUT_CODECS, VideoConverter
from ..processors.video_downloader import VideoDownloader
from ..utils.file_selection import expand_paths


MAX_WAIT_SECONDS = 50
FINAL_STATES = {"completed", "failed", "cancelled", "interrupted"}
READ_ONLY_TOOLS = {"list_approved_folders", "list_approved_files", "list_jobs", "get_job", "wait_for_job", "inspect_pdf", "run_review_signatures"}

# Lo que un trabajo cuenta de cada archivo, además de sus resultados.
_DETAIL_KEYS = ("note", "plan", "privacy", "edits", "warnings", "warning_details", "removed_signatures", "signatures", "empty_signature_fields")

MANAGEMENT_TOOLS = (
    {
        "name": "list_approved_folders",
        "description": "Lista las carpetas que el usuario autorizó desde Configuración de Everend Utensils.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_approved_files",
        "description": "Explora archivos dentro de una carpeta aprobada; devuelve rutas y metadatos, no el contenido.",
        "input_schema": {
            "type": "object",
            "properties": {
                "folder_id": {"type": "string", "description": "Identificador devuelto por list_approved_folders."},
                "relative_path": {"type": "string", "description": "Subcarpeta relativa opcional."},
                "recursive": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 200},
            },
            "required": ["folder_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_jobs",
        "description": "Lista la cola y el historial local de trabajos de Everend Utensils.",
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
                "status": {
                    "type": "string",
                    "enum": ["queued", "running", "completed", "failed", "cancelled", "interrupted"],
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_job",
        "description": "Devuelve el estado, progreso, resultados y error de un trabajo local.",
        "input_schema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "wait_for_job",
        "description": "Espera a que un trabajo termine y devuelve sus resultados. Úsala en lugar de consultar get_job en bucle.",
        "input_schema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "wait_seconds": {"type": "integer", "minimum": 1, "maximum": MAX_WAIT_SECONDS, "default": MAX_WAIT_SECONDS},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "inspect_pdf",
        "description": "Lee un PDF sin modificarlo: texto por página, tamaños, campos de formulario, firmas y páginas escaneadas. "
        "Consúltala antes de run_edit_pdf.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Ruta absoluta del PDF en una carpeta aprobada."},
                "pages": {"type": "string", "description": "Páginas, por ejemplo «1-3,5». Si se omite, todas."},
                "include_text": {"type": "boolean", "default": True},
                "max_chars": {"type": "integer", "minimum": 500, "maximum": 100000, "default": 20000},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "cancel_job",
        "description": "Cancela un trabajo pendiente o solicita la cancelación del que está procesándose.",
        "input_schema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
)


_SERIES_PARAMETERS: dict[str, dict[str, Any]] = {
    "table": {"type": "string", "minLength": 1, "description": "Ruta absoluta de la tabla .xlsx o .csv, también en una carpeta aprobada. La primera fila con datos tiene los títulos de las columnas."},
    "sheet": {"type": "string", "description": "Hoja del libro de Excel. Si se omite, la primera visible."},
    "matching": {
        "type": "object",
        "description": "Pares dato de la plantilla: columna de la tabla, por ejemplo {\"nombre\": \"Nombre completo\"}. \"\" deja el dato en blanco y null conserva lo que tiene la plantilla. "
        "Lo que no indiques se une por el nombre, sin distinguir mayúsculas, acentos ni espacios.",
    },
    "rows": {"type": "string", "description": "Números de fila de la tabla, por ejemplo «2-10,15». Si se omite, todas."},
    "name_pattern": {"type": "string", "description": "Nombre de los archivos, por ejemplo «Constancia {nombre}». Admite cualquier columna, {fila} y {plantilla}."},
    "join": {"type": "boolean", "default": False, "description": "true reúne todos los documentos en un solo PDF en lugar de crear uno por fila."},
}


_RENAME_PARAMETERS: dict[str, dict[str, Any]] = {
    "name_pattern": {"type": "string", "default": DEFAULT_PATTERN, "description": "Nombre de las copias con las piezas {fecha}, {tipo}, {numero}, {emisor} y {original}. Una pieza sin dato seguro se omite."},
    "folders": {"type": "string", "enum": list(FOLDERS), "default": "none", "description": "Subcarpetas para las copias: year por el año del documento, issuer por quien lo emitió."},
    "names": {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "description": "Pares ruta del archivo: nombre elegido, que tiene prioridad sobre la propuesta. Admite una subcarpeta, por ejemplo {\"C:/docs/scan1.pdf\": \"2024/Factura F001-12\"}.",
    },
    "skip": {"type": "array", "items": {"type": "string"}, "description": "Rutas de los archivos que no se deben copiar."},
}


SCAN_PROPERTIES: dict[str, dict[str, Any]] = {
    "scan_mode": {"type": "string", "enum": ["auto", "color", "bw", "photo"], "default": "auto", "description": "auto limpia los documentos en color y deja las demás fotos sin cambios; color; bw, blanco y negro, pesa menos; photo no recorta ni cambia los colores."},
    "page_size": {"type": "string", "enum": ["auto", "a4", "letter"], "default": "auto", "description": "auto usa el tamaño de cada hoja; las tarjetas van a tamaño real en una página A4."},
    "one_per_photo": {"type": "boolean", "default": False, "description": "true crea un PDF por foto; false, uno solo con todas."},
    "two_sided": {"type": "boolean", "default": False, "description": "true pone cada dos fotos en una página: el frente y el dorso de una tarjeta, en ese orden."},
    "recognize_text": {"type": "boolean", "default": True, "description": "Añade el texto reconocido para poder buscarlo y gira las hojas que estén de lado o al revés. Si no hay OCR, el PDF se crea igual y se avisa."},
    "order": {"type": "array", "items": {"type": "string"}, "description": "Rutas o nombres de las fotos en el orden deseado. Las que falten van al final. Si se omite, se usa el orden de input_files."},
    "photos": {
        "type": "array",
        "description": "Correcciones, solo para las fotos que las necesiten.",
        "items": {
            "type": "object",
            "properties": {
                "file": {"type": "string", "description": "Ruta o nombre de la foto."},
                "corners": {
                    "type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                    "description": "Esquinas de la hoja como [x, y] entre 0 y 1, sobre la foto derecha: arriba izquierda, arriba derecha, abajo derecha y abajo izquierda. [[0,0],[1,0],[1,1],[0,1]] usa la foto completa.",
                },
                "rotation": {"type": "integer", "enum": [0, 90, 180, 270], "description": "Giro en el sentido del reloj después de enderezar. Si se indica, no se busca el sentido del texto."},
                "mode": {"type": "string", "enum": ["auto", "color", "bw", "photo"]},
                "exclude": {"type": "boolean", "description": "true deja la foto fuera del PDF."},
            },
            "required": ["file"],
        },
    },
}


def _parameter_property(operation_id: str, name: str) -> dict[str, Any]:
    if name == "url":
        return {"type": "string", "description": "Enlaces de video autorizados, separados por espacios o saltos de línea."}
    if name == "quality" and operation_id == "youtube_download":
        return {"type": "string", "enum": ["best", "2160", "1440", "1080", "720", "480", "360"], "default": "best", "description": "Resolución máxima para descargas de video."}
    if name == "format" and operation_id == "youtube_download":
        return {"type": "string", "enum": [*VideoDownloader.VIDEO_FORMATS, *AUDIO_OUTPUT_CODECS], "default": "mp4"}
    if name == "container" and operation_id == "convert_video":
        return {"type": "string", "enum": [*sorted(VideoConverter.OUTPUT_CONTAINERS), *AUDIO_OUTPUT_CODECS], "default": "mp4"}
    if name == "profile" and operation_id == "convert_video":
        return {"type": "string", "enum": ["compatible", "editing"], "default": "compatible", "description": "El perfil editing requiere MOV."}
    if name == "format" and operation_id == "convert_format":
        formats = ImageProcessor.get_supported_output_formats()
        values = [str(item.get("format", "")).upper() for item in formats if item.get("format")]
        return {"type": "string", "enum": values or ["PNG", "JPEG", "WEBP"], "description": "Formato de imagen de salida disponible en este sistema."}
    if name == "language":
        return {"type": "string", "default": "es", "description": "Idioma hablado; usa un código como es o en."}
    if name == "watermark_text":
        return {"type": "string", "minLength": 1, "description": "Texto que se añadirá en diagonal a cada página."}
    if name in {"width", "height"}:
        return {"type": "integer", "minimum": 1, "description": "Dimensión de salida en píxeles."}
    if name == "ocr_language":
        return {"type": "string", "enum": ["auto", "es", "en", "fr", "de", "pt", "it", "zh", "ja", "ko", "ru"], "default": "auto", "description": "Idioma del documento. auto usa el del sistema."}
    if name == "all_pages":
        return {"type": "boolean", "default": False, "description": "true rehace la capa de texto de todas las páginas; úsalo solo si el texto reconocido antes es incorrecto o si hay imágenes con texto en páginas normales."}
    if operation_id == "redact_personal_data" and name != "ocr_language":
        return {
            "confirm": {"type": "array", "items": {"type": "string"}, "description": "Los id de la propuesta (preview_only) que el usuario confirmó. Solo se oculta lo que figure aquí."},
            "same_value": {"type": "boolean", "default": True, "description": "Oculta también los demás lugares del archivo con el mismo valor que un dato confirmado."},
            "categories": {"type": "array", "items": {"type": "string", "enum": list(CATEGORIES)}, "description": "Sin confirm: oculta todos los hallazgos seguros de estas categorías, sin revisión. Úsalo solo si el usuario lo pidió así."},
            "include_possible": {"type": "boolean", "default": False, "description": "Con categories: incluye también los hallazgos dudosos."},
            "private_words": {"type": "array", "items": {"type": "string", "minLength": 2}, "description": "Nombres o palabras del usuario que también se buscan. Sin confirm se ocultan todas. Si vinieron en la propuesta, repítelas al confirmar. No se guardan en el historial."},
            "read_images": {"type": "boolean", "default": True, "description": "Lee con OCR las páginas escaneadas y censura también la imagen."},
        }[name]
    if name == "password":
        return {"type": "string", "minLength": 1, "description": "Contraseña que indicó el usuario. No la inventes ni la repitas en tus respuestas. No se guarda en el historial."}
    if name in {"allow_print", "allow_copy", "allow_modify"}:
        return {"type": "boolean", "default": name == "allow_print", "description": {"allow_print": "Permite imprimir.", "allow_copy": "Permite copiar texto e imágenes.", "allow_modify": "Permite modificar, comentar y rellenar."}[name]}
    if name == "edits":
        return edits_schema()
    if operation_id == "fill_series":
        return _SERIES_PARAMETERS[name]
    if operation_id == "rename_by_content":
        return _RENAME_PARAMETERS[name]
    if operation_id == "scan_photos":
        return SCAN_PROPERTIES[name]
    if name == "page_ranges":
        return {"type": "string", "description": "Rangos separados por comas; cada uno genera un archivo. Ejemplo: 1-3,5,8-. Tiene prioridad sobre pages_per_file."}
    if name == "compression":
        return {"type": "string", "enum": list(PDFProcessor.COMPRESSION_LEVELS), "default": "balanced", "description": "light no toca las imágenes; balanced las lleva a 150 ppp; strong, a 96 ppp."}
    if name == "group_by_file":
        return {"type": "boolean", "default": True, "description": "true crea una carpeta por PDF; false reúne todo en una sola carpeta."}
    if name == "skip_duplicates":
        return {"type": "boolean", "default": True, "description": "Guarda una sola vez las imágenes repetidas dentro de un PDF."}
    if name == "min_size":
        return {"type": "integer", "minimum": 0, "default": 0, "description": "Descarta imágenes con un lado menor que este valor en píxeles."}
    if name == "dpi":
        return {"type": "integer", "minimum": 36, "maximum": 1200, "default": 200, "description": "Resolución de las imágenes."}
    if name == "pages_per_file":
        return {"type": "integer", "minimum": 1, "default": 1}
    if name == "scale":
        return {"type": "integer", "enum": [2, 3, 4], "default": 4}
    if name == "tile_size":
        return {"type": "integer", "minimum": 0, "default": 256, "description": "Tamaño de mosaico; 0 procesa la imagen completa."}
    if name == "quality":
        return {"type": "integer", "minimum": 1, "maximum": 100, "description": "Calidad de imagen de 1 a 100."}
    if name in {"x", "y"}:
        return {"type": "integer", "minimum": 0, "description": "Coordenada de recorte en píxeles."}
    if name in {"crop_width", "crop_height"}:
        return {"type": "integer", "minimum": 1}
    return {"type": "integer", "minimum": 1}


def _extension_summary(extensions: frozenset[str]) -> str:
    """Lista corta: Pillow admite decenas de formatos y repetirlos encarece cada consulta."""
    common = [item for item in (".jpg", ".png", ".webp", ".gif", ".tif", ".bmp", ".heic", ".mp4", ".mov", ".mkv", ".webm", ".avi", ".mp3", ".wav", ".m4a") if item in extensions]
    if len(extensions) <= 10 or not common:
        return ", ".join(sorted(extensions))
    return f"{', '.join(common)} y otros {len(extensions) - len(common)} formatos"


def _required_parameters(operation_id: str) -> set[str]:
    optional = {
        "youtube_download": {"quality", "format"},
        "convert_video": {"container", "profile"},
        "split_pdf": {"pages_per_file", "page_ranges"},
        "compress_pdf": {"compression"},
        "extract_images": {"group_by_file", "skip_duplicates", "min_size"},
        "pdf_to_images": {"dpi", "group_by_file"},
        "ocr_pdf": {"ocr_language", "all_pages"},
        "redact_personal_data": set(OperationRegistry.get("redact_personal_data").parameters),
        "scan_photos": {"scan_mode", "page_size", "one_per_photo", "two_sided", "recognize_text", "ocr_language", "order", "photos"},
        "protect_pdf": {"allow_print", "allow_copy", "allow_modify"},
        "enhance_image": {"scale", "tile_size"},
        "audio_to_text": {"language"},
        "fill_series": {"sheet", "matching", "rows", "name_pattern", "join"},
        "rename_by_content": {"name_pattern", "folders", "names", "skip", "ocr_language"},
    }
    return set(OperationRegistry.get(operation_id).parameters) - optional.get(operation_id, set())


def _json_parameter_name(operation_id: str, parameter: str) -> str:
    if operation_id == "crop_image":
        return {"width": "crop_width", "height": "crop_height"}.get(parameter, parameter)
    return parameter


def operation_tool(operation_id: str) -> dict[str, Any]:
    definition = OperationRegistry.get(operation_id)
    OperationRegistry.require_person(operation_id, False)
    properties: dict[str, Any] = {}
    required: list[str] = []
    if operation_id == "youtube_download":
        properties.update({name: _parameter_property(operation_id, name) for name in definition.parameters})
        required.append("url")
    else:
        properties["input_files"] = {
            "type": "array",
            "items": {"type": "string", "description": "Ruta absoluta de un archivo en una carpeta aprobada."},
            "minItems": definition.min_files,
            **({"maxItems": definition.max_files} if definition.max_files is not None else {}),
            "description": f"Archivos de entrada compatibles: {_extension_summary(definition.extensions)}."
            + (" Usa input_files, input_folder o ambos." if definition.max_files is None else ""),
        }
        if definition.max_files is None:
            properties["input_files"].pop("minItems", None)
            properties["input_folder"] = {"type": "string", "description": "Ruta absoluta de una carpeta aprobada (o una subcarpeta) para procesar todos sus archivos compatibles."}
            properties["pattern"] = {"type": "string", "default": "*", "description": "Filtro para input_folder, por ejemplo factura*.pdf."}
            properties["recursive"] = {"type": "boolean", "default": False, "description": "Incluye las subcarpetas de input_folder."}
        elif definition.min_files > 0:
            required.append("input_files")
        for name in definition.parameters:
            json_name = _json_parameter_name(operation_id, name)
            properties[json_name] = _parameter_property(operation_id, name)
            if name in _required_parameters(operation_id):
                required.append(json_name)
    if definition.review:
        properties["preview_only"] = {"type": "boolean", "default": False, "description": "true devuelve la propuesta sin crear archivos. Muéstrala al usuario y aplica solo lo que confirme."}
    properties["wait_seconds"] = {
        "type": "integer", "minimum": 0, "maximum": MAX_WAIT_SECONDS, "default": 20,
        "description": "Segundos que se espera el resultado antes de responder. Usa 0 para no esperar.",
    }
    batch_hint = {
        "each": " Admite varios archivos: procesa cada uno por separado y un fallo no detiene a los demás.",
        "compare": " Requiere exactamente dos archivos, en el orden anterior y posterior. El resultado resume cada diferencia.",
        "combine": " Todos los archivos se unen en un único resultado, en el orden recibido.",
    }.get(definition.batch_mode, "")
    return {
        "name": f"run_{operation_id}",
        "title": definition.label,
        "description": f"{definition.description}{batch_hint} Nunca modifica los originales. Si termina a tiempo devuelve las rutas de salida; si no, un job_id para wait_for_job.",
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


def all_mcp_tools() -> list[dict[str, Any]]:
    operations = [operation_tool(definition.operation_id) for definition in OperationRegistry.for_agents()]
    return operations + list(MANAGEMENT_TOOLS)


def mcp_tool_count() -> int:
    return len(all_mcp_tools())


def _collect_inputs(jobs: JobStore, definition: Any, arguments: dict[str, Any]) -> list[str]:
    """Resuelve archivos y carpetas; todo debe pertenecer a una carpeta aprobada."""
    found = [str(jobs.approved_file(path)) for path in arguments.get("input_files", [])]
    if arguments.get("input_folder"):
        folder = jobs.approved_directory(arguments["input_folder"])
        pattern = str(arguments.get("pattern") or "*")
        if ".." in pattern or Path(pattern).is_absolute():
            raise ValueError("«pattern» solo admite nombres como factura*.pdf.")
        expanded = expand_paths([folder], definition.extensions, bool(arguments.get("recursive", False)), pattern)
        if expanded["truncated"]:
            raise ValueError("La carpeta tiene demasiados archivos. Usa «pattern» o una subcarpeta para reducirlos.")
        found.extend(str(jobs.approved_file(path)) for path in expanded["files"])
        if not found:
            raise ValueError(f"No hay archivos compatibles en {folder} con el patrón «{pattern}».")
    if not found and definition.min_files:
        raise ValueError("Indica input_files o input_folder." if definition.max_files is None else "Indica input_files.")
    return list(dict.fromkeys(found))


def _job_summary(job: dict[str, Any]) -> dict[str, Any]:
    """Respuesta breve y uniforme, con el siguiente paso cuando hace falta."""
    metadata = job.get("metadata") or {}
    summary: dict[str, Any] = {
        "job_id": job["id"],
        "operation_id": job["operation_id"],
        "status": job["status"],
        "progress": job["progress"],
        "output_files": job["output_files"],
    }
    if metadata.get("failed_count"):
        summary["failed_files"] = [{"input": item["input"], "error": item["error"]} for item in metadata["items"] if item["status"] == "failed"]
    items = metadata.get("items") or []
    notes = [
        {"input": item["input"], **{key: item[key] for key in _DETAIL_KEYS if item.get(key)}}
        for item in items
        if any(item.get(key) for key in _DETAIL_KEYS)
    ]
    if notes:
        summary["details"] = notes
    if not notes:
        summary.update({key: metadata[key] for key in ("note", "plan", "warnings", "removed_signatures") if metadata.get(key)})
    if job["operation_id"] == "compare_pdfs" and "identical" in metadata:
        summary["comparison"] = {key: value for key, value in metadata.items() if key not in {"operation_id", "label"}}
    if job.get("error"):
        summary["error"] = job["error"]
    if job["status"] not in FINAL_STATES:
        summary["next_step"] = f"El trabajo sigue en curso. Llama a wait_for_job con job_id={job['id']}."
    return summary


def _validate_value(value: Any, schema: dict[str, Any], key: str) -> None:
    kind = schema.get("type")
    valid = {
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "array": lambda item: isinstance(item, list),
        "object": lambda item: isinstance(item, dict),
    }.get(kind, lambda _: True)
    if not valid(value):
        raise ValueError(f"El campo «{key}» debe ser {kind or 'válido'}.")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"El valor de «{key}» no está entre las opciones permitidas.")
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        raise ValueError(f"El campo «{key}» no puede estar vacío.")
    if isinstance(value, (int, float)):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            raise ValueError(f"El valor de «{key}» está fuera del rango permitido.")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            raise ValueError(f"La cantidad de archivos en «{key}» no es válida.")
        item_schema = schema.get("items", {})
        for index, item in enumerate(value):
            _validate_value(item, item_schema, f"{key}[{index}]")


def _validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> None:
    if not isinstance(arguments, dict):
        raise ValueError("Los argumentos de la herramienta deben ser un objeto.")
    properties = schema.get("properties", {})
    extra = set(arguments) - set(properties)
    if extra:
        raise ValueError(f"Campo no reconocido: {sorted(extra)[0]}.")
    missing = set(schema.get("required", [])) - set(arguments)
    if missing:
        raise ValueError(f"Falta el campo obligatorio: {sorted(missing)[0]}.")
    for key, value in arguments.items():
        _validate_value(value, properties[key], key)


def _tool_text(value: Any, is_error: bool = False):
    from mcp.types import CallToolResult, TextContent

    structured = value if isinstance(value, dict) else {"items": value}
    structured = json.loads(json.dumps(structured, ensure_ascii=False, default=str))

    rendered = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return CallToolResult(content=[TextContent(type="text", text=rendered)], structured_content=structured, is_error=is_error)


def create_server(store: Optional[JobStore] = None):
    from mcp.server import Server
    from mcp.types import ListToolsResult, Tool, ToolAnnotations

    jobs = JobStore() if store is None else store
    recover_abandoned_jobs(jobs)
    manager = JobManager(jobs)
    tools = all_mcp_tools()
    tool_schemas = {tool["name"]: tool for tool in tools}

    async def list_tools(_context: Any, _params: Any) -> ListToolsResult:
        return ListToolsResult(
            tools=[
                Tool(
                    name=item["name"],
                    title=item.get("title"),
                    description=item["description"],
                    input_schema=item["input_schema"],
                    annotations=ToolAnnotations(
                        read_only_hint=item["name"] in READ_ONLY_TOOLS,
                        destructive_hint=False,
                        open_world_hint=item["name"] == "run_youtube_download",
                    ),
                )
                for item in tools
            ]
        )

    async def wait_for(job_id: str, seconds: int) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + seconds
        while True:
            job = await asyncio.to_thread(jobs.get_job, job_id)
            if job is None:
                raise KeyError("No se encontró ese trabajo.")
            if job["status"] in FINAL_STATES or asyncio.get_running_loop().time() >= deadline:
                return job
            await asyncio.sleep(0.25)

    async def call_tool(_context: Any, params: Any):
        name = params.name
        arguments = params.arguments or {}
        try:
            tool = tool_schemas.get(name)
            if tool is None:
                raise ValueError(f"Herramienta desconocida: {name}.")
            _validate_arguments(tool["input_schema"], arguments)

            if name == "list_approved_folders":
                return _tool_text(jobs.list_approved_folders())
            if name == "list_approved_files":
                return _tool_text(
                    jobs.browse_approved_files(
                        arguments["folder_id"],
                        arguments.get("relative_path", ""),
                        bool(arguments.get("recursive", False)),
                        int(arguments.get("limit", 200)),
                    )
                )
            if name == "list_jobs":
                return _tool_text(
                    jobs.list_jobs(int(arguments.get("limit", 100)), arguments.get("status"))
                )
            if name == "get_job":
                item = jobs.get_job(arguments["job_id"])
                if item is None:
                    raise KeyError("No se encontró ese trabajo.")
                return _tool_text(item)
            if name == "wait_for_job":
                job = await wait_for(arguments["job_id"], int(arguments.get("wait_seconds", MAX_WAIT_SECONDS)))
                return _tool_text(_job_summary(job), is_error=job["status"] == "failed")
            if name == "inspect_pdf":
                path = jobs.approved_file(arguments["path"])
                if path.suffix.lower() != ".pdf":
                    raise ValueError("inspect_pdf solo admite archivos PDF.")
                return _tool_text(
                    await asyncio.to_thread(
                        inspect_for_agent,
                        path,
                        arguments.get("pages", ""),
                        bool(arguments.get("include_text", True)),
                        int(arguments.get("max_chars", 20000)),
                    )
                )
            if name == "cancel_job":
                item = jobs.cancel(arguments["job_id"])
                if item is None:
                    raise KeyError("No se encontró ese trabajo.")
                return _tool_text(item)

            operation_id = name.removeprefix("run_")
            definition = OperationRegistry.get(operation_id)
            approved_files = _collect_inputs(jobs, definition, arguments)
            if not definition.supports([Path(path) for path in approved_files]):
                raise ValueError(
                    f"La operación {operation_id} no admite esta cantidad o tipo de archivos. "
                    f"Extensiones permitidas: {', '.join(sorted(definition.extensions)) or 'ninguna'}."
                )
            parameters = {}
            for parameter in definition.parameters:
                json_name = _json_parameter_name(operation_id, parameter)
                if json_name in arguments:
                    parameters[parameter] = arguments[json_name]
            if definition.review and arguments.get("preview_only"):
                parameters["preview_only"] = True
            if operation_id == "fill_series":
                parameters["table"] = str(jobs.approved_file(parameters["table"]))
            if operation_id == "youtube_download":
                urls = VideoDownloader.split_urls(str(parameters.get("url") or ""))
                if not urls:
                    raise ValueError("Pega al menos un enlace de video para continuar.")
                for url in urls:
                    VideoDownloader.validate_url(url)
            if operation_id == "convert_format":
                image_format = str(parameters["format"])
                parameters["extension"] = ".jpg" if image_format.upper() == "JPEG" else f".{image_format.lower()}"
            if operation_id == "edit_pdf":
                PDFEditScript.validate(parameters["edits"])
                for path in PDFEditScript.image_paths(parameters["edits"]):
                    jobs.approved_file(path)
            created = manager.enqueue(operation_id, approved_files, parameters, approval_required=True)
            manager.wake()
            job = await wait_for(created["id"], int(arguments.get("wait_seconds", 20)))
            return _tool_text(_job_summary(job), is_error=job["status"] == "failed")
        except Exception as exc:  # noqa: BLE001 - los errores de negocio se devuelven como resultados MCP
            message = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
            failure = {"error": message}
            if isinstance(exc, PermissionError) and "aprobada" in message:
                failure["next_step"] = "Consulta list_approved_folders. Si falta la carpeta, pide a la persona que la autorice en Configuración → MCP."
            return _tool_text(failure, is_error=True)

    server = Server(
        "everend-utensils",
        version="0.1.0",
        instructions=(
            "Everend Utensils procesa documentos, imágenes, audio y video en este equipo. Flujo habitual: "
            "1) list_approved_folders para saber dónde puedes leer; 2) run_<operación> con input_files o, para un "
            "lote, input_folder y pattern; 3) si la respuesta no trae el resultado, wait_for_job con su job_id. "
            "Para modificar un PDF, lee primero su contenido con inspect_pdf y envía los cambios a run_edit_pdf. "
            "Firmar es un acto de la persona: solo ella firma, desde la aplicación. Puedes revisar firmas y preparar un "
            "campo vacío con add_signature_field, pero no pidas certificados ni sus contraseñas. "
            "Los originales nunca se modifican: cada resultado es un archivo nuevo y su ruta llega en output_files."
        ),
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )
    return server, manager


class LoopbackRequestGuard:
    """Restringe Host y Origin a localhost antes de que llegue al transporte MCP."""

    def __init__(self, app: Any, port: int) -> None:
        self.app = app
        self.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value.decode("latin1") for key, value in scope.get("headers", [])}
        host = headers.get("host", "").lower()
        origin = headers.get("origin")
        origin_ok = origin is None
        if origin is not None:
            parsed = urlsplit(origin)
            origin_ok = parsed.scheme == "http" and parsed.netloc.lower() in self.allowed_hosts
        if host not in self.allowed_hosts or not origin_ok:
            await send({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"Everend Utensils MCP accepts loopback clients only."})
            return
        await self.app(scope, receive, send)


async def _serve_stdio(server: Any) -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(prog="everend-bridge --mcp")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("--port debe estar entre 1024 y 65535")

    logging.basicConfig(level=logging.WARNING, stream=__import__("sys").stderr)
    server, manager = create_server()
    try:
        if args.transport == "stdio":
            asyncio.run(_serve_stdio(server))
            return

        import uvicorn

        app = LoopbackRequestGuard(server.streamable_http_app(), args.port)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
    finally:
        manager.shutdown(interrupt_all=False)


if __name__ == "__main__":
    main()
