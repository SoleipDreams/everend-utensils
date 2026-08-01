"""Comprobación del motor usando exactamente el protocolo JSONL de Tauri."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


EXPECTED_TOOL_COUNT = 14


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    request = {"id": "doctor-list-tools", "command": "list_tools"}
    shutdown = {"id": "doctor-shutdown", "command": "shutdown"}
    payload = "\n".join(json.dumps(item) for item in (request, shutdown)) + "\n"

    try:
        completed = subprocess.run(
            [sys.executable, "-m", "src.bridge.cli"],
            cwd=root,
            input=payload,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=15,
            check=False,
        )
    except OSError as error:
        print(f"No se pudo iniciar el puente Python: {error}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print("El puente Python no respondió en 15 segundos.", file=sys.stderr)
        return 1

    messages: list[dict[str, object]] = []
    for line in completed.stdout.splitlines():
        try:
            message = json.loads(line)
        except json.JSONDecodeError as error:
            print(f"El puente devolvió JSON inválido: {error}", file=sys.stderr)
            return 1
        if isinstance(message, dict):
            messages.append(message)

    catalog = next(
        (
            message
            for message in messages
            if message.get("id") == "doctor-list-tools"
            and message.get("type") == "result"
            and message.get("ok") is True
        ),
        None,
    )
    tools = catalog.get("tools") if catalog else None
    if completed.returncode != 0 or not isinstance(tools, list):
        details = completed.stderr.strip() or "No se recibió la respuesta list_tools."
        print(f"El puente Python no pudo devolver el catálogo: {details}", file=sys.stderr)
        return 1

    operation_ids = {tool.get("operation_id") for tool in tools if isinstance(tool, dict)}
    if len(tools) < EXPECTED_TOOL_COUNT or "audio_to_text" not in operation_ids:
        print(
            f"Catálogo incompleto: {len(tools)} herramientas; falta Audio o alguna operación.",
            file=sys.stderr,
        )
        return 1

    print(f"Raíz del motor: {root}")
    print(f"Python: {Path(sys.executable)}")
    print(f"Herramientas disponibles: {len(tools)} (Audio incluido)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
