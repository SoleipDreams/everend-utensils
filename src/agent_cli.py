"""Línea de comandos de Everend Utensils para personas, scripts y agentes sin MCP.

    python -m src.agent_cli tools
    python -m src.agent_cli describe extract_images
    python -m src.agent_cli run extract_images informes/ --set min_size=100 --json
    python -m src.agent_cli inspect contrato.pdf --json
    python -m src.agent_cli run edit_pdf contrato.pdf --params cambios.json --json

Códigos de salida: 0 correcto, 1 error, 2 uso incorrecto, 3 lote terminado con algunos archivos fallidos.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path
from typing import Any, Optional

from .core.models import OperationRequest
from .core.operation_registry import OperationRegistry


# Campos del esquema MCP que la CLI ya cubre con sus propios argumentos.
_TRANSPORT_FIELDS = {"input_files", "input_folder", "pattern", "recursive", "wait_seconds"}


def _schema(operation_id: str) -> dict[str, Any]:
    from .mcp.server import operation_tool

    schema = operation_tool(operation_id)["input_schema"]
    return {
        "properties": {name: value for name, value in schema["properties"].items() if name not in _TRANSPORT_FIELDS},
        "required": [name for name in schema["required"] if name not in _TRANSPORT_FIELDS],
    }


def _describe(definition: Any) -> dict[str, Any]:
    return {
        "operation_id": definition.operation_id,
        "label": definition.label,
        "category": definition.category,
        "description": definition.description,
        "batch_mode": definition.batch_mode,
        "min_files": definition.min_files,
        "max_files": definition.max_files,
        "extensions": sorted(definition.extensions),
        "parameters": _schema(definition.operation_id),
    }


def _operations() -> list[Any]:
    return [definition for definition in OperationRegistry.all() if definition.execution_mode == "batch"]


def _parameters(operation_id: str, assignments: list[str], params_file: Optional[str]) -> dict[str, Any]:
    from .mcp.server import _json_parameter_name, _validate_arguments

    values: dict[str, Any] = {}
    if params_file:
        raw = sys.stdin.read() if params_file == "-" else Path(params_file).read_text(encoding="utf-8-sig")
        values = json.loads(raw)
        if isinstance(values, list) and operation_id == "edit_pdf":
            values = {"edits": values}
        if not isinstance(values, dict):
            raise ValueError("--params debe contener un objeto JSON.")
    schema = _schema(operation_id)
    for assignment in assignments:
        name, separator, raw = assignment.partition("=")
        if not separator:
            raise ValueError(f"Escribe los ajustes como nombre=valor; se recibió «{assignment}».")
        kind = schema["properties"].get(name, {}).get("type")
        try:
            values[name] = raw if kind in (None, "string") else json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"«{name}» debe ser {kind}; se recibió «{raw}».") from exc
    _validate_arguments(schema, values)
    parameters = {
        name: values[_json_parameter_name(operation_id, name)]
        for name in OperationRegistry.get(operation_id).parameters
        if _json_parameter_name(operation_id, name) in values
    }
    if OperationRegistry.get(operation_id).review and values.get("preview_only"):
        parameters["preview_only"] = True
    if operation_id == "convert_format":
        image_format = str(parameters["format"])
        parameters["extension"] = ".jpg" if image_format.upper() == "JPEG" else f".{image_format.lower()}"
    return parameters


def _run(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    from .core.operation_service import OperationService
    from .utils.config import Config
    from .utils.file_manager import OutputManager
    from .utils.file_selection import expand_paths

    definition = OperationRegistry.get(args.operation)
    if definition.execution_mode != "batch":
        raise ValueError(f"«{args.operation}» solo está disponible en la aplicación. Para automatizar cambios usa edit_pdf.")
    parameters = _parameters(args.operation, args.set, args.params)
    selection = expand_paths(args.inputs, definition.extensions, args.recursive, args.pattern)
    if selection["truncated"]:
        raise ValueError("Hay demasiados archivos. Usa --pattern o una subcarpeta para reducirlos.")
    files = selection["files"]
    if definition.min_files and not files:
        raise ValueError("No hay archivos compatibles en las rutas indicadas.")

    output = Path(args.output or Config().get_output_folder())
    service = OperationService(OutputManager(output, create_subfolders=not args.flat))

    def show(message: str) -> None:
        if not args.quiet:
            print(message, file=sys.stderr)

    with contextlib.redirect_stdout(sys.stderr):
        result = service.run(OperationRequest(args.operation, files, parameters, output), status_callback=show)
    failed = int(result.metadata.get("failed_count", 0))
    return (3 if failed else 0), {
        "ok": not failed,
        "operation_id": args.operation,
        "output_files": [str(path) for path in result.output_files],
        "metadata": result.metadata,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="everend", description="Procesa documentos, imágenes, audio y video en este equipo.")
    commands = parser.add_subparsers(dest="command", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", action="store_true", help="Escribe un único objeto JSON en la salida estándar.")

    commands.add_parser("tools", parents=[shared], help="Lista las operaciones disponibles.")
    describe = commands.add_parser("describe", parents=[shared], help="Muestra los ajustes de una operación.")
    describe.add_argument("operation")

    run = commands.add_parser("run", parents=[shared], help="Ejecuta una operación sobre archivos o carpetas.")
    run.add_argument("operation")
    run.add_argument("inputs", nargs="*", help="Archivos o carpetas.")
    run.add_argument("--set", action="append", default=[], metavar="NOMBRE=VALOR", help="Ajuste de la operación; se puede repetir.")
    run.add_argument("--params", metavar="ARCHIVO", help="Ajustes en un archivo JSON, o - para leerlos de la entrada estándar.")
    run.add_argument("--output", help="Carpeta de resultados. Por defecto, la configurada en la aplicación.")
    run.add_argument("--pattern", default="*", help="Filtro para las carpetas, por ejemplo factura*.pdf.")
    run.add_argument("--recursive", action="store_true", help="Incluye las subcarpetas.")
    run.add_argument("--flat", action="store_true", help="No crea subcarpetas por tipo.")
    run.add_argument("--quiet", action="store_true", help="Oculta el progreso.")

    inspect = commands.add_parser("inspect", parents=[shared], help="Lee un PDF sin modificarlo.")
    inspect.add_argument("file")
    inspect.add_argument("--pages", default="", help="Páginas, por ejemplo 1-3,5.")
    inspect.add_argument("--no-text", action="store_true")
    inspect.add_argument("--max-chars", type=int, default=20000)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    code = 0
    try:
        if args.command == "tools":
            payload: dict[str, Any] = {"ok": True, "operations": [_describe(definition) for definition in _operations()]}
            text = "\n".join(f"{item['operation_id']:<18} {item['description']}" for item in payload["operations"])
        elif args.command == "describe":
            payload = {"ok": True, **_describe(OperationRegistry.get(args.operation))}
            text = json.dumps(payload, ensure_ascii=False, indent=2)
        elif args.command == "inspect":
            from .processors.pdf_edit_script import inspect_for_agent

            path = Path(args.file).expanduser()
            if not path.is_file():
                raise FileNotFoundError(f"No se encontró el archivo: {path}")
            payload = {"ok": True, **inspect_for_agent(path, args.pages, not args.no_text, max(1, args.max_chars))}
            text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        else:
            code, payload = _run(args)
            failures = [f"ERROR {item['input']}: {item['error']}" for item in payload["metadata"].get("items", []) if item["status"] == "failed"]
            text = "\n".join([*payload["output_files"], *failures])
            if payload["metadata"].get("plan") and not args.json:
                text = json.dumps(payload["metadata"]["plan"], ensure_ascii=False, indent=2, default=str)
            if not args.json:
                for item in payload["metadata"].get("items", []):
                    for warning in item.get("warnings") or []:
                        print(f"AVISO {item['input']}: {warning}", file=sys.stderr)
    except (KeyError, ValueError, FileNotFoundError) as exc:
        code = 2
        payload = {"ok": False, "error": str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)}
        text = f"Error: {payload['error']}"
    except Exception as exc:  # noqa: BLE001 - los scripts necesitan un error legible, no una traza
        code = 1
        payload = {"ok": False, "error": str(exc)}
        text = f"Error: {exc}"
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, default=str))
    else:
        print(text, file=sys.stderr if not payload["ok"] and code != 3 else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
