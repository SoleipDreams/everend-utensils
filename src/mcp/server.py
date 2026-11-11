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


def _parameter_property(operation_id: str, name: str) -> dict[str, Any]:
    if name == "url":
        return {"type": "string", "format": "uri", "description": "URL del video autorizado para descargar."}
    if name == "quality" and operation_id == "youtube_download":
        return {"type": "string", "enum": ["best", "2160", "1440", "1080", "720", "480", "360"], "default": "best"}
    if name == "format" and operation_id == "youtube_download":
        return {"type": "string", "enum": ["mp4", "webm"], "default": "mp4"}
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


def _required_parameters(operation_id: str) -> set[str]:
    optional = {
        "youtube_download": {"quality", "format"},
        "split_pdf": {"pages_per_file"},
        "enhance_image": {"scale", "tile_size"},
        "audio_to_text": {"language"},
    }
    return set(OperationRegistry.get(operation_id).parameters) - optional.get(operation_id, set())


def _json_parameter_name(operation_id: str, parameter: str) -> str:
    if operation_id == "crop_image":
        return {"width": "crop_width", "height": "crop_height"}.get(parameter, parameter)
    return parameter


def operation_tool(operation_id: str) -> dict[str, Any]:
    definition = OperationRegistry.get(operation_id)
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
            "description": f"Archivos de entrada compatibles: {', '.join(sorted(definition.extensions))}.",
        }
        if definition.min_files > 0:
            required.append("input_files")
        for name in definition.parameters:
            json_name = _json_parameter_name(operation_id, name)
            properties[json_name] = _parameter_property(operation_id, name)
            if name in _required_parameters(operation_id):
                required.append(json_name)
    return {
        "name": f"run_{operation_id}",
        "title": definition.label,
        "description": f"{definition.description} El trabajo se añade a la cola local y devuelve su identificador.",
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


def all_mcp_tools() -> list[dict[str, Any]]:
    operations = [
        operation_tool(definition.operation_id)
        for definition in OperationRegistry.all()
        if definition.execution_mode == "batch"
    ]
    return operations + list(MANAGEMENT_TOOLS)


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

    rendered = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return CallToolResult(content=[TextContent(type="text", text=rendered)], is_error=is_error)


def create_server(store: Optional[JobStore] = None):
    from mcp.server import Server
    from mcp.types import ListToolsResult, Tool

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
                )
                for item in tools
            ]
        )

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
            if name == "cancel_job":
                item = jobs.cancel(arguments["job_id"])
                if item is None:
                    raise KeyError("No se encontró ese trabajo.")
                return _tool_text(item)

            operation_id = name.removeprefix("run_")
            definition = OperationRegistry.get(operation_id)
            input_files = arguments.get("input_files", [])
            approved_files = [str(jobs.approved_file(path)) for path in input_files]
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
            if operation_id == "youtube_download":
                parsed_url = urlsplit(str(parameters.get("url", "")))
                if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                    raise ValueError("La URL debe usar http o https y señalar a un proveedor compatible.")
            if operation_id == "convert_format":
                image_format = str(parameters["format"])
                parameters["extension"] = ".jpg" if image_format.upper() == "JPEG" else f".{image_format.lower()}"
            created = manager.enqueue(operation_id, approved_files, parameters, approval_required=True)
            manager.wake()
            return _tool_text(
                {
                    "job_id": created["id"],
                    "operation_id": operation_id,
                    "status": created["status"],
                    "message": "Trabajo añadido a la cola FIFO local. Consulta el progreso con get_job o list_jobs.",
                }
            )
        except Exception as exc:  # noqa: BLE001 - los errores de negocio se devuelven como resultados MCP
            return _tool_text({"error": str(exc)}, is_error=True)

    server = Server(
        "everend-utensils",
        version="0.1.0",
        instructions=(
            "Everend Utensils procesa archivos localmente. Solo se aceptan entradas dentro de carpetas que "
            "el usuario haya aprobado en la aplicación. Los trabajos se ejecutan en una cola FIFO persistente."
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
