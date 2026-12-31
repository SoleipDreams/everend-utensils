"""Servidor JSONL para conectar Tauri u otras interfaces con el motor Python.

Cada línea de entrada es una solicitud JSON y cada línea de salida es un evento
JSON. stdout se reserva para el protocolo; los mensajes de librerías se envían
a stderr para no romper el canal de comunicación.
"""

from __future__ import annotations

import contextlib
import base64
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from ..core.models import CancellationToken
from ..core.job_queue import JobManager, JobStore, recover_abandoned_jobs
from ..core.operation_registry import OperationRegistry
from ..core.plans import plan_operation
from ..processors.audio_processor import AudioProcessor
from ..processors.image_processor import ImageProcessor
from ..processors.pdf_processor import PDFProcessor
from ..processors.pdf_editor_processor import PDFEditorProcessor
from ..processors.rename_journal import RenameJournal
from ..processors.video_converter import VideoConverter
from ..utils.config import Config
from ..utils.file_selection import describe_file, expand_paths
from .preview import PreviewQueue
from .protocol import list_image_formats, list_tools, request_id, response, validate_files


class BridgeServer:
    """Procesa solicitudes JSONL y publica eventos de ejecución."""

    def __init__(self) -> None:
        self._tokens: dict[str, CancellationToken] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._protocol_stdout = sys.stdout
        self._previews = PreviewQueue(self.emit)
        self._job_store = JobStore()
        recover_abandoned_jobs(self._job_store)
        self._jobs = JobManager(self._job_store, event_callback=self.emit)
        self._mcp_process: subprocess.Popen[bytes] | None = None
        self._mcp_port: int | None = None
        self._mcp_error: str | None = None
        config = Config()
        if config.get_mcp_http_enabled():
            try:
                self._start_mcp_http(config.get_mcp_http_port())
            except Exception as exc:  # noqa: BLE001 - se refleja el error en Configuración
                self._mcp_error = str(exc)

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

        if command == "video_dependencies":
            self.emit(response(identifier, type="result", **VideoConverter.dependency_status()))
            return True

        if command == "install_video_dependencies":
            try:
                self.emit(response(identifier, type="result", **VideoConverter.install_dependencies()))
            except Exception as exc:  # noqa: BLE001 - los errores de instalación llegan a la UI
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

        if command == "get_mcp_settings":
            self._get_mcp_settings(identifier)
            return True

        if command == "set_mcp_settings":
            self._set_mcp_settings(payload, identifier)
            return True

        if command == "list_jobs":
            try:
                jobs = self._job_store.list_jobs(
                    int(payload.get("limit", 100)),
                    str(payload["status"]) if payload.get("status") else None,
                )
                self.emit(response(identifier, type="result", ok=True, jobs=jobs))
            except Exception as exc:  # noqa: BLE001 - errores serializables para la interfaz
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
            return True

        if command == "list_approved_folders":
            self.emit(response(identifier, type="result", ok=True, folders=self._job_store.list_approved_folders()))
            return True

        if command == "add_approved_folder":
            try:
                folder = self._job_store.add_approved_folder(str(payload.get("path", "")))
                self.emit(response(identifier, type="result", ok=True, folder=folder, folders=self._job_store.list_approved_folders()))
            except Exception as exc:  # noqa: BLE001 - ruta no válida o inaccesible
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
            return True

        if command == "remove_approved_folder":
            removed = self._job_store.remove_approved_folder(str(payload.get("folder_id", "")))
            self.emit(response(identifier, type="result", ok=removed, folders=self._job_store.list_approved_folders()))
            return True

        if command == "set_output_settings":
            self._set_output_settings(payload, identifier)
            return True

        if command == "expand_paths":
            try:
                operation_id = str(payload.get("operation_id") or "")
                extensions = (
                    OperationRegistry.get(operation_id).extensions
                    if operation_id
                    else {extension for definition in OperationRegistry.all() for extension in definition.extensions}
                )
                expanded = expand_paths(payload.get("paths", []), extensions, bool(payload.get("recursive", True)))
                expanded["files"] = [describe_file(path) for path in expanded["files"]]
                self.emit(response(identifier, type="result", ok=True, **expanded))
            except Exception as exc:  # noqa: BLE001 - ruta inexistente o sin permisos
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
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

        if command == "check_pdf_signatures":
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    check = PDFEditorProcessor().check_signatures(
                        Path(str(payload.get("input_file", ""))), dict(payload.get("manifest") or {}),
                        str(payload.get("password", "")), dict(payload.get("signature") or {}) or None,
                    )
                self.emit(response(identifier, type="result", ok=True, signature_check=check))
            except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
            return True

        if command == "list_certificates":
            # Aparte, para que un controlador de tarjeta lento no detenga las demás solicitudes.
            threading.Thread(target=self._list_certificates, args=(identifier,), daemon=True).start()
            return True

        if command == "extract_pdf_fonts":
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    fonts = PDFEditorProcessor().extract_fonts(
                        Path(str(payload.get("input_file", ""))), int(payload.get("page_index", -1)),
                        list(payload.get("xrefs") or []), str(payload.get("password", "")),
                    )
                self.emit(response(identifier, type="result", ok=True, fonts=fonts))
            except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
                self.emit(response(identifier, type="error", ok=False, reason=str(exc)))
            return True

        if command == "preview_pdf_page":
            self._previews.submit(payload)
            return True

        if command == "plan_operation":
            self._start_plan(payload, identifier)
            return True

        # Cambiar el nombre de los originales solo existe aquí, para la aplicación: no es una operación del catálogo.
        if command in {"check_renames", "rename_files", "undo_rename", "list_renames"}:
            self._rename(command, payload, identifier)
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
            job = self._job_store.cancel(target_id)
            if token is None and job is None:
                self.emit(response(identifier, type="result", ok=False, reason="Operación no encontrada."))
                self.emit(response(target_id, type="error", ok=False, reason="Operación no encontrada."))
            else:
                if token is not None:
                    token.cancel()
                self._jobs.wake()
                self.emit({**response(identifier, type="cancel_requested", ok=True, status=job.get("status") if job else "running"), "request_id": target_id})
                if job and job.get("status") == "cancelled":
                    self.emit(
                        response(
                            target_id,
                            type="error",
                            ok=False,
                            reason=job.get("error") or "Trabajo cancelado antes de iniciar.",
                        )
                    )
            return True

        if command == "shutdown":
            self._stop.set()
            self.emit(response(identifier, type="result", ok=True, message="Servidor detenido."))
            return False

        self.emit(response(identifier, type="error", ok=False, reason=f"Comando desconocido: {command}"))
        return True

    def _rename(self, command: str, payload: dict[str, Any], identifier: str) -> None:
        journal = RenameJournal()
        try:
            if command == "check_renames":
                result = {"items": journal.check(list(payload.get("items") or []))}
            elif command == "rename_files":
                result = journal.apply(list(payload.get("items") or []))
            elif command == "undo_rename":
                result = journal.undo(str(payload.get("rename_id") or ""))
            else:
                result = {"renames": journal.list()}
            self.emit(response(identifier, type="result", ok=True, **result))
        except (OSError, ValueError) as exc:
            self.emit(response(identifier, type="error", ok=False, reason=str(exc)))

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

    def _get_mcp_settings(self, identifier: str) -> None:
        from ..mcp.server import mcp_tool_count

        config = Config()
        enabled = config.get_mcp_http_enabled()
        port = config.get_mcp_http_port()
        running = self._mcp_process is not None and self._mcp_process.poll() is None
        ready = self._mcp_ready(port) if running else False
        command, args, environment = self._stdio_command()
        snippet: dict[str, Any] = {"command": command, "args": args}
        if environment:
            snippet["env"] = environment
        self.emit(
            response(
                identifier,
                type="result",
                ok=True,
                mcp_settings={
                    "http_enabled": enabled,
                    "port": port,
                    "running": bool(running and ready),
                    "endpoint": f"http://127.0.0.1:{port}/mcp",
                    "stdio_available": importlib.util.find_spec("mcp") is not None,
                    "tool_count": mcp_tool_count(),
                    "stdio_config": json.dumps({"mcpServers": {"everend-utensils": snippet}}, ensure_ascii=False, indent=2),
                    "last_error": self._mcp_error,
                },
                approved_folders=self._job_store.list_approved_folders(),
                jobs=self._job_store.list_jobs(20),
            )
        )

    def _set_mcp_settings(self, payload: dict[str, Any], identifier: str) -> None:
        try:
            enabled = bool(payload.get("http_enabled", False))
            port = int(payload.get("port", 8765))
            if not 1024 <= port <= 65535:
                raise ValueError("El puerto debe estar entre 1024 y 65535.")
            if enabled:
                self._start_mcp_http(port)
            else:
                self._stop_mcp_http()
                self._mcp_error = None
            config = Config()
            config.set_mcp_http_port(port)
            config.set_mcp_http_enabled(enabled)
            config.settings.sync()
            self._get_mcp_settings(identifier)
        except Exception as exc:  # noqa: BLE001 - se conserva la causa para Configuración
            self._mcp_error = str(exc)
            self.emit(response(identifier, type="error", ok=False, reason=str(exc)))

    @staticmethod
    def _stdio_command() -> tuple[str, list[str], dict[str, str]]:
        executable = str(Path(sys.executable).resolve())
        if getattr(sys, "frozen", False):
            return executable, ["--mcp", "--transport", "stdio"], {}
        project_root = str(Path.cwd().resolve())
        return executable, ["-m", "src.bridge.cli", "--mcp", "--transport", "stdio"], {"PYTHONPATH": project_root}

    @staticmethod
    def _mcp_ready(port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return True
        except OSError:
            return False

    def _start_mcp_http(self, port: int) -> None:
        if self._mcp_process is not None:
            if self._mcp_process.poll() is None and self._mcp_port == port and self._mcp_ready(port):
                return
            self._stop_mcp_http()

        if getattr(sys, "frozen", False):
            command = [sys.executable, "--mcp", "--transport", "streamable-http", "--port", str(port)]
        else:
            command = [
                sys.executable,
                "-m",
                "src.bridge.cli",
                "--mcp",
                "--transport",
                "streamable-http",
                "--port",
                str(port),
            ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self._mcp_process = subprocess.Popen(
            command,
            cwd=str(Path.cwd()),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        self._mcp_port = port
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self._mcp_process.poll() is not None:
                exit_code = self._mcp_process.returncode
                self._mcp_process = None
                self._mcp_port = None
                raise RuntimeError(f"El servidor MCP local terminó durante el arranque (código {exit_code}).")
            if self._mcp_ready(port):
                self._mcp_error = None
                return
            time.sleep(0.1)
        self._stop_mcp_http()
        raise TimeoutError("El servidor MCP no abrió el puerto local dentro del tiempo esperado.")

    def _stop_mcp_http(self) -> None:
        child = self._mcp_process
        if child is None:
            self._mcp_port = None
            return
        if child.poll() is None:
            try:
                self._job_store.interrupt_unfinished(owner_pid=child.pid)
            except Exception:
                pass
            child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)
        self._mcp_process = None
        self._mcp_port = None

    def _preview_image(self, payload: dict[str, Any], identifier: str) -> None:
        """Devuelve una miniatura segura para representar un recorte visual."""
        input_file = Path(str(payload.get("input_file", ""))).expanduser()
        if not input_file.is_file():
            self.emit(response(identifier, type="error", ok=False, reason="No se encontró la imagen seleccionada."))
            return

        try:
            with Image.open(input_file) as source:
                # Igual que en el PDF exportado: la foto se muestra derecha.
                preview = ImageOps.exif_transpose(source)
                width, height = preview.size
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
        validation = validate_files(operation_id, input_files)
        if not validation["valid"]:
            self.emit(response(identifier, type="error", ok=False, **validation))
            return

        try:
            output_folder = Path(payload["output_folder"]) if payload.get("output_folder") else None
            job = self._jobs.enqueue(
                operation_id,
                [str(path) for path in input_files],
                parameters,
                job_id=identifier,
                output_folder=output_folder,
                from_person=True,
            )
            self._jobs.wake()
            self.emit(response(identifier, type="accepted", ok=True, job_id=job["id"], status=job["status"]))
        except Exception as exc:  # noqa: BLE001 - el error llega al flujo actual de la interfaz
            self.emit(response(identifier, type="error", ok=False, reason=str(exc)))

    def _list_certificates(self, identifier: str) -> None:
        """Certificados de Windows para que la persona elija uno. La lista no se guarda ni se registra."""
        try:
            from ..processors.windows_certificates import list_certificates

            self.emit(response(identifier, type="result", ok=True, certificate_list=list_certificates()))
        except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
            self.emit(response(identifier, type="error", ok=False, reason=str(exc)))

    def _start_plan(self, payload: dict[str, Any], identifier: str) -> None:
        """La propuesta no pasa por la cola: puede contener datos personales y el historial no debe guardarla."""
        token = CancellationToken()
        self._tokens[identifier] = token
        worker = threading.Thread(target=self._run_plan, args=(identifier, payload, token), daemon=True)
        self._threads[identifier] = worker
        self.emit(response(identifier, type="accepted", ok=True))
        worker.start()

    def _run_plan(self, identifier: str, payload: dict[str, Any], token: CancellationToken) -> None:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                plan = plan_operation(
                    str(payload.get("operation_id", "")),
                    [Path(file) for file in payload.get("input_files", [])],
                    dict(payload.get("parameters") or {}),
                    lambda value: self.emit(response(identifier, type="progress", ok=True, value=value)),
                    token,
                )
            self.emit(response(identifier, type="result", ok=True, plan=plan))
        except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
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
        self._jobs.shutdown(interrupt_all=True)
        self._stop_mcp_http()
        self._previews.close()
        for token in self._tokens.values():
            token.cancel()
        for worker in self._threads.values():
            worker.join(timeout=2)


def main() -> None:
    arguments = sys.argv[1:]
    if arguments[:1] == ["--cli"]:
        from ..agent_cli import main as cli_main

        sys.exit(cli_main(arguments[1:]))
    if arguments[:1] == ["--preview-worker"]:
        from .preview import main as preview_main

        preview_main()
        return
    if "--mcp" in arguments:
        from ..mcp.server import main as mcp_main

        position = arguments.index("--mcp")
        mcp_main(arguments[position + 1 :])
        return
    # Tauri/Rust escribe y lee UTF-8. En Windows los streams heredados pueden
    # usar la página de códigos del sistema y dañar las rutas con acentos.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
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
