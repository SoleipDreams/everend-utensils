"""Servidor JSONL para conectar Tauri u otras interfaces con el motor Python.

Cada línea de entrada es una solicitud JSON y cada línea de salida es un evento
JSON. stdout se reserva para el protocolo; los mensajes de librerías se envían
a stderr para no romper el canal de comunicación.
"""

from __future__ import annotations

import contextlib
import base64
import io
import json
import sys
import threading
import traceback
from pathlib import Path
from typing import Any

from PIL import Image

from ..core.models import CancellationToken, OperationRequest
from ..core.operation_service import OperationService
from ..processors.audio_processor import AudioProcessor
from ..processors.image_processor import ImageProcessor
from ..processors.pdf_processor import PDFProcessor
from ..processors.pdf_editor_processor import PDFEditorProcessor
from ..utils.config import Config
from ..utils.file_manager import OutputManager as FileManager
from .protocol import list_image_formats, list_tools, request_id, response, validate_files


class BridgeServer:
    """Procesa solicitudes JSONL y publica eventos de ejecución."""

    def __init__(self) -> None:
        self._tokens: dict[str, CancellationToken] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._protocol_stdout = sys.stdout

    def emit(self, payload: dict[str, Any]) -> None:
        with self._write_lock:
            self._protocol_stdout.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
            self._protocol_stdout.flush()

    def handle(self, payload: dict[str, Any]) -> bool:
        command = payload.get("command")
        identifier = request_id(payload)

        if command == "list_tools":
            self.emit(response(identifier, type="result", ok=True, tools=list_tools()))
            return True

        if command == "audio_dependencies":
            self.emit(response(identifier, type="result", **AudioProcessor.dependency_status()))
            return True

        if command == "install_audio_dependencies":
            try:
                self.emit(response(identifier, type="result", **AudioProcessor.install_dependencies()))
            except Exception as exc:  # noqa: BLE001 - los errores de instalación deben llegar a la UI
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
            return True

        if command == "list_image_formats":
            self.emit(response(identifier, type="result", ok=True, formats=list_image_formats()))
            return True

        if command == "preview_image":
            self._preview_image(payload, identifier)
            return True

        if command == "get_output_settings":
            config = Config()
            self.emit(
                response(
                    identifier,
                    type="result",
                    ok=True,
                    output_settings={
                        "output_folder": str(config.get_output_folder()),
                        "create_subfolders": config.get_create_output_subfolders(),
                    },
                )
            )
            return True

        if command == "set_output_settings":
            self._set_output_settings(payload, identifier)
            return True

        if command == "validate_files":
            result = validate_files(
                str(payload.get("operation_id", "")),
                payload.get("input_files", []),
                check_exists=bool(payload.get("check_exists", True)),
            )
            self.emit(response(identifier, type="result", ok=result["valid"], **result))
            return True

        if command == "inspect_pdf":
            input_file = Path(str(payload.get("input_file", "")))
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    document = PDFEditorProcessor().inspect(input_file, str(payload.get("password", "")))
                self.emit(response(identifier, type="result", ok=True, document=document))
            except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
            return True

        if command == "export_pdf_session":
            self._start_editor_export(payload, identifier)
            return True

        if command == "run_operation":
            self._start_operation(payload, identifier)
            return True

        if command == "cancel_operation":
            target_id = str(payload.get("request_id", ""))
            token = self._tokens.get(target_id)
            if token is None:
                self.emit(response(identifier, type="result", ok=False, reason="Operación no encontrada."))
            else:
                token.cancel()
                self.emit(response(identifier, type="cancel_requested", ok=True, request_id=target_id))
            return True

        if command == "shutdown":
            self._stop.set()
            self.emit(response(identifier, type="result", ok=True, message="Servidor detenido."))
            return False

        self.emit(response(identifier, type="error", ok=False, reason=f"Comando desconocido: {command}"))
        return True

    def _set_output_settings(self, payload: dict[str, Any], identifier: str) -> None:
        raw_folder = str(payload.get("output_folder", "")).strip()
        if not raw_folder:
            self.emit(response(identifier, type="error", ok=False, reason="La carpeta de salida es obligatoria."))
            return

        folder = Path(raw_folder).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            folder = folder.resolve()
        except OSError as exc:
            self.emit(
                response(
                    identifier,
                    type="error",
                    ok=False,
                    reason=f"No se pudo preparar la carpeta de salida: {exc}",
                )
            )
            return

        config = Config()
        create_subfolders = bool(payload.get("create_subfolders", True))
        config.set_output_folder(str(folder))
        config.set_create_output_subfolders(create_subfolders)
        config.settings.sync()
        self.emit(
            response(
                identifier,
                type="result",
                ok=True,
                output_settings={
                    "output_folder": str(folder),
                    "create_subfolders": create_subfolders,
                },
            )
        )

    def _preview_image(self, payload: dict[str, Any], identifier: str) -> None:
        """Devuelve una miniatura segura para representar un recorte visual."""
        input_file = Path(str(payload.get("input_file", ""))).expanduser()
        if not input_file.is_file():
            self.emit(response(identifier, type="error", ok=False, reason="No se encontró la imagen seleccionada."))
            return

        try:
            with Image.open(input_file) as source:
                width, height = source.size
                preview = source.copy()
                resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", getattr(Image, "LANCZOS", 1))
                preview.thumbnail((1400, 900), resampling)
                if "A" in preview.getbands():
                    canvas = Image.new("RGBA", preview.size, "white")
                    canvas.alpha_composite(preview.convert("RGBA"))
                    preview = canvas.convert("RGB")
                else:
                    preview = preview.convert("RGB")
                buffer = io.BytesIO()
                preview.save(buffer, format="JPEG", quality=84, optimize=True)
        except Exception as exc:  # noqa: BLE001 - el error debe llegar a la interfaz
            self.emit(response(identifier, type="error", ok=False, reason=f"No se pudo previsualizar la imagen: {exc}"))
            return

        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        self.emit(
            response(
                identifier,
                type="result",
                ok=True,
                preview={
                    "data_uri": f"data:image/jpeg;base64,{encoded}",
                    "width": width,
                    "height": height,
                },
            )
        )

    def _start_operation(self, payload: dict[str, Any], identifier: str) -> None:
        operation_id = str(payload.get("operation_id", ""))
        input_files = [Path(file) for file in payload.get("input_files", [])]
        parameters = dict(payload.get("parameters", {}))
        output_folder = Path(payload["output_folder"]) if payload.get("output_folder") else None
        validation = validate_files(operation_id, input_files)
        if not validation["valid"]:
            self.emit(response(identifier, type="error", ok=False, **validation))
            return

        token = CancellationToken()
        self._tokens[identifier] = token
        worker = threading.Thread(
            target=self._run_operation,
            args=(identifier, operation_id, input_files, parameters, output_folder, token),
            daemon=True,
        )
        self._threads[identifier] = worker
        worker.start()
        self.emit(response(identifier, type="accepted", ok=True))

    def _run_operation(
        self,
        identifier: str,
        operation_id: str,
        input_files: list[Path],
        parameters: dict[str, Any],
        output_folder: Path | None,
        token: CancellationToken,
    ) -> None:
        try:
            config = Config()
            manager = FileManager(
                output_folder or config.get_output_folder(),
                create_subfolders=config.get_create_output_subfolders(),
            )
            service = OperationService(
                manager,
                PDFProcessor(),
                ImageProcessor(),
                AudioProcessor(),
            )
            request = OperationRequest(operation_id, input_files, parameters, output_folder)

            def report(progress: int) -> None:
                self.emit(response(identifier, type="progress", ok=True, value=progress))

            def report_status(message: str) -> None:
                self.emit(response(identifier, type="console", ok=True, message=message))

            with contextlib.redirect_stdout(sys.stderr):
                result = service.run(
                    request,
                    progress_callback=report,
                    cancellation_token=token,
                    status_callback=report_status,
                )
            self.emit(
                response(
                    identifier,
                    type="result",
                    ok=True,
                    output_files=[str(path) for path in result.output_files],
                    metadata=result.metadata,
                )
            )
        except Exception as exc:  # noqa: BLE001 - el bridge debe devolver errores serializables
            traceback.print_exc(file=sys.stderr)
            self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
        finally:
            self._tokens.pop(identifier, None)
            self._threads.pop(identifier, None)

    def _start_editor_export(self, payload: dict[str, Any], identifier: str) -> None:
        input_file = Path(str(payload.get("input_file", "")))
        output_file = Path(str(payload.get("output_file", "")))
        if input_file.suffix.lower() != ".pdf" or not input_file.exists():
            self.emit(response(identifier, type="error", ok=False, reason="Selecciona un PDF de origen valido."))
            return
        if output_file.suffix.lower() != ".pdf":
            self.emit(response(identifier, type="error", ok=False, reason="El archivo de salida debe terminar en .pdf."))
            return

        token = CancellationToken()
        self._tokens[identifier] = token
        worker = threading.Thread(
            target=self._run_editor_export,
            args=(identifier, input_file, output_file, payload, token),
            daemon=True,
        )
        self._threads[identifier] = worker
        worker.start()
        self.emit(response(identifier, type="accepted", ok=True))

    def _run_editor_export(
        self,
        identifier: str,
        input_file: Path,
        output_file: Path,
        payload: dict[str, Any],
        token: CancellationToken,
    ) -> None:
        try:
            def report(progress: int) -> None:
                self.emit(response(identifier, type="progress", ok=True, value=progress))

            with contextlib.redirect_stdout(sys.stderr):
                result = PDFEditorProcessor().export(
                    input_file,
                    output_file,
                    dict(payload.get("manifest") or {}),
                    password=str(payload.get("password", "")),
                    signature=dict(payload.get("signature") or {}) or None,
                    progress_callback=report,
                    cancellation_token=token,
                )
                output_files = [Path(path) for path in result["output_files"]]
                final_pdf = output_files[0]
                post_actions = set((payload.get("manifest") or {}).get("export_options", {}).get("post_actions", []))
                if "images" in post_actions:
                    token.raise_if_cancelled()
                    output_files.extend(ImageProcessor().pdf_to_images(final_pdf, final_pdf.parent / f"{final_pdf.stem}_paginas"))
                if "word" in post_actions:
                    token.raise_if_cancelled()
                    output_files.append(PDFProcessor().pdf_to_word(final_pdf, final_pdf.with_suffix(".docx")))
                if "text" in post_actions:
                    token.raise_if_cancelled()
                    text_path = final_pdf.with_name(f"{final_pdf.stem}_texto.txt")
                    PDFProcessor().extract_text(final_pdf, text_path)
                    output_files.append(text_path)
                if "embedded_images" in post_actions:
                    token.raise_if_cancelled()
                    output_files.extend(PDFProcessor().extract_images(final_pdf, final_pdf.parent / f"{final_pdf.stem}_imagenes"))
                result["output_files"] = [str(path) for path in output_files]
            self.emit(response(identifier, type="result", ok=True, **result))
        except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
            traceback.print_exc(file=sys.stderr)
            self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
        finally:
            self._tokens.pop(identifier, None)
            self._threads.pop(identifier, None)

    def shutdown(self) -> None:
        for token in self._tokens.values():
            token.cancel()
        for worker in self._threads.values():
            worker.join(timeout=2)


def main() -> None:
    # Tauri/Rust lee stdout como UTF-8. En Windows el stream heredado puede
    # usar la página de códigos de la consola y romper el JSON con acentos.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    server = BridgeServer()
    server.emit({"protocol_version": 1, "type": "ready"})
    try:
        for line in sys.stdin:
            if server._stop.is_set():
                break
            if not line.strip():
                continue
            payload: Any = {}
            try:
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    raise ValueError("La solicitud debe ser un objeto JSON.")
                if not server.handle(payload):
                    break
            except Exception as exc:  # noqa: BLE001 - el canal debe continuar disponible
                server.emit(
                    response(
                        request_id(payload) if isinstance(payload, dict) else "anonymous",
                        type="error",
                        ok=False,
                        reason=str(exc),
                    )
                )
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
