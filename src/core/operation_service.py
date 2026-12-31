"""Servicio de aplicación para ejecutar operaciones sin depender de Qt."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any, Callable, List, Optional

from .models import CancellationToken, ItemCallback, OperationRequest, OperationResult, ProgressCallback, StatusCallback
from .operation_registry import OperationRegistry
from .plans import plan_operation
from ..processors.audio_processor import AudioProcessor
from ..processors.image_processor import ImageProcessor
from ..processors.pdf_processor import PDFProcessor
from ..processors.pdf_tools import PDFTools
from ..processors.pdf_privacy import redact_personal_data, validate_redaction
from ..processors.photo_scan import scan_to_pdf
from ..processors.pdf_edit_script import PDFEditScript, review_for_agent
from ..processors.pdf_series import run_series
from ..processors import pdf_signature
from ..processors.pdf_signature import inspect_signatures, removal_details
from ..processors.rename_by_content import check_rename, copy_renamed
from ..processors.video_downloader import VideoDownloader
from ..processors.video_converter import AUDIO_OUTPUT_CODECS, VideoConverter
from ..utils.file_manager import OutputManager as FileManager, available_folder, available_path


class OperationService:
    """Orquesta procesadores, rutas de salida y validaciones de una operación."""

    def __init__(
        self,
        file_manager: FileManager,
        pdf_processor: Optional[PDFProcessor] = None,
        image_processor: Optional[ImageProcessor] = None,
        audio_processor: Optional[AudioProcessor] = None,
        youtube_processor: Optional[VideoDownloader] = None,
        video_converter: Optional[VideoConverter] = None,
    ) -> None:
        self.file_manager = file_manager
        self.pdf_processor = pdf_processor or PDFProcessor()
        self.image_processor = image_processor or ImageProcessor()
        self.audio_processor = audio_processor or AudioProcessor()
        self.youtube_processor = youtube_processor or VideoDownloader()
        self.video_converter = video_converter or VideoConverter()

    def run(
        self,
        request: OperationRequest,
        progress_callback: Optional[ProgressCallback] = None,
        cancellation_token: Optional[CancellationToken] = None,
        status_callback: Optional[StatusCallback] = None,
        item_callback: Optional[ItemCallback] = None,
    ) -> OperationResult:
        token = cancellation_token or CancellationToken()
        definition = OperationRegistry.get(request.operation_id)
        OperationRegistry.require_person(request.operation_id, request.from_person)
        if definition.execution_mode != "batch":
            raise ValueError(f"La operación «{definition.label}» requiere una interfaz interactiva.")
        files = [Path(path) for path in request.input_files]
        if not definition.supports(files):
            raise ValueError(f"Los archivos seleccionados no son compatibles con «{definition.label}».")
        missing = [path for path in files if not path.exists()]
        if missing:
            raise FileNotFoundError(f"No se encontró el archivo: {missing[0]}")
        if request.operation_id == "audio_to_text":
            self._validate_audio_dependencies()
        elif request.operation_id == "convert_video":
            self._validate_video_dependencies()

        if definition.review and request.parameters.get("preview_only"):
            # Para las IA y la línea de comandos: la misma propuesta que la persona revisa en la aplicación.
            plan = plan_operation(request.operation_id, files, request.parameters, progress_callback, token)
            return OperationResult([], {"operation_id": request.operation_id, "label": definition.label, "plan": plan})

        output_root = Path(request.output_folder or self.file_manager.base_output)
        output_root.mkdir(parents=True, exist_ok=True)
        self._report(progress_callback, 10)
        token.raise_if_cancelled()

        operation = request.operation_id
        params = request.parameters
        outputs: List[Path]
        metadata: dict[str, Any] = {"operation_id": operation, "label": definition.label}

        if operation == "youtube_download":
            urls = VideoDownloader.split_urls(str(params.get("url") or ""))
            if not urls:
                raise ValueError("Pega al menos un enlace de video para continuar.")
            quality = str(params.get("quality", "best"))
            container = str(params.get("format", "mp4")).strip().lower().lstrip(".")
            folder = self.file_manager.get_output_directory("audio" if container in AUDIO_OUTPUT_CODECS else "video")

            def report_youtube_progress(value: int) -> None:
                self._report(progress_callback, max(10, min(99, int(value))))

            def report_youtube_status(message: str) -> None:
                self._report_status(status_callback, message)

            if len(urls) == 1:
                result = self.youtube_processor.download_video(
                    urls[0],
                    folder,
                    quality=quality,
                    container=container,
                    progress_callback=report_youtube_progress,
                    status_callback=report_youtube_status,
                    cancellation_checker=lambda: token.is_cancelled,
                )
                outputs = [Path(result["output_path"])]
                metadata.update({key: value for key, value in result.items() if key != "output_path"})
            else:
                outputs, errors = self._download_batch(
                    urls, folder, quality, container, token, report_youtube_progress, report_youtube_status
                )
                metadata["download_errors"] = errors
        elif operation == "merge_pdfs":
            output = self._output("pdf", files[0].stem, "fusionado", ".pdf")
            signatures = [signature for path in files for signature in self._signatures(path)]
            outputs = [self.pdf_processor.merge_pdfs(files, output)]
            metadata.update(removal_details(signatures))
        elif operation == "compare_pdfs":
            output = self._output("pdf", files[1].stem, "comparado", ".pdf")
            metadata.update(PDFTools.compare_pdfs(files[0], files[1], output, lambda value: self._report(progress_callback, 10 + int(value * 0.88)), token))
            outputs = [output]
        elif operation == "images_to_pdf":
            output = self._output("pdf", "imagenes", "pdf", ".pdf")
            outputs = [self.pdf_processor.images_to_pdf(files, output)]
        elif operation == "fill_series":
            outputs, details = run_series(files[0], params, lambda: self._output_folder("pdf", f"{files[0].stem}_serie"),
                                          lambda value: self._report(progress_callback, 10 + int(value * 0.88)), lambda message: self._report_status(status_callback, message), token)
            metadata.update(details)
        elif operation == "scan_photos":
            outputs, details = scan_to_pdf(
                files, params, lambda stem: self._output("pdf", stem, "escaneado", ".pdf"),
                lambda value: self._report(progress_callback, 10 + int(value * 0.88)), token, lambda message: self._report_status(status_callback, message),
            )
            metadata.update(details)
        elif operation == "crop_image":
            output = self._output("image", files[0].stem, "recortado", files[0].suffix)
            outputs = [self.image_processor.crop_image(files[0], output, int(params["x"]), int(params["y"]), int(params["width"]), int(params["height"]))]
        elif operation == "sign_pdf":
            # Un solo firmante para todo el lote: Windows no tiene que abrir la clave ni pedir el PIN para cada archivo.
            with pdf_signature.open_signer(self._signature_settings(params)) as signer:
                outputs = self._run_each(files, operation, {**params, "signer": signer}, metadata, token, progress_callback, status_callback, item_callback)
        elif definition.batch_mode == "each":
            self._validate_parameters(operation, params)
            outputs = self._run_each(files, operation, params, metadata, token, progress_callback, status_callback, item_callback)
        else:
            raise ValueError(f"La operación «{operation}» aún no está implementada.")

        token.raise_if_cancelled()
        self._report(progress_callback, 100)
        return OperationResult(outputs, metadata)

    # Reescriben el PDF, así que las firmas que tuviera dejan de valer. «edit_pdf» informa por su cuenta.
    _REWRITES_PDF = frozenset({"split_pdf", "compress_pdf", "add_watermark", "ocr_pdf", "protect_pdf", "unlock_pdf"})

    @staticmethod
    def _signatures(source: Path, password: str = "") -> list[dict[str, Any]]:
        try:
            return inspect_signatures(source, password)
        except Exception:  # noqa: BLE001 - si no se puede abrir, la propia operación explica el motivo
            return []

    @staticmethod
    def _signature_settings(params: dict[str, Any]) -> dict[str, Any]:
        return {
            "source": params.get("certificate_source"), "certificate_path": params.get("certificate_path"), "certificate_id": params.get("certificate_id"),
            "password": params.get("certificate_password") or "", "visible": bool(params.get("visible", False)), "stamp_page": params.get("stamp_page") or "last",
            "stamp_corner": params.get("stamp_corner"), "stamp_label": params.get("stamp_label"), "tsa_url": params.get("tsa_url"),
            "reason": params.get("signature_reason"), "location": params.get("signature_location"),
        }

    def _output(self, kind: str, stem: str, suffix: str, extension: str) -> Path:
        """Ruta libre: dos entradas con el mismo nombre nunca se pisan entre sí."""
        return available_path(self.file_manager.get_output_path(kind, self.file_manager.generate_filename(stem, suffix, extension)))

    def _output_folder(self, kind: str, name: str) -> Path:
        folder = self.file_manager.get_output_directory(kind)
        return available_folder(folder / name) if self.file_manager.create_subfolders else folder

    @staticmethod
    def _validate_parameters(operation: str, params: dict[str, Any]) -> None:
        """Detecta ajustes no válidos una sola vez, antes de tocar el primer archivo."""
        if operation == "add_watermark" and not str(params.get("watermark_text", "")).strip():
            raise ValueError("Escribe el texto de la marca de agua antes de continuar.")
        if operation == "split_pdf" and not str(params.get("page_ranges") or "").strip() and int(params.get("pages_per_file") or 1) < 1:
            raise ValueError("Las páginas por archivo deben ser 1 o más.")
        if operation == "compress_pdf" and params.get("compression", "balanced") not in PDFProcessor.COMPRESSION_LEVELS:
            raise ValueError(f"Nivel de compresión no compatible: {params.get('compression')}")
        if operation == "pdf_to_images" and not 36 <= int(params.get("dpi") or 200) <= 1200:
            raise ValueError("La resolución debe estar entre 36 y 1200 DPI.")
        if operation in {"protect_pdf", "unlock_pdf"} and not str(params.get("password") or ""):
            raise ValueError("Escribe la contraseña para continuar.")
        if operation == "redact_personal_data":
            validate_redaction(params)
        if operation == "edit_pdf":
            PDFEditScript.validate(params.get("edits"))
        if operation == "convert_video":
            container = str(params.get("container", "mp4")).strip().lower().lstrip(".")
            profile = str(params.get("profile", "compatible")).strip().lower()
            if container not in AUDIO_OUTPUT_CODECS and container not in VideoConverter.OUTPUT_CONTAINERS:
                raise ValueError(f"Formato de salida no compatible: {container}")
            if profile not in {"compatible", "editing"}:
                raise ValueError(f"Perfil de video no compatible: {profile}")
            if profile == "editing" and container != "mov":
                raise ValueError("El perfil ProRes para edición requiere el contenedor MOV.")

    def _run_each(
        self,
        files: list[Path],
        operation: str,
        params: dict[str, Any],
        metadata: dict[str, Any],
        token: CancellationToken,
        progress_callback: Optional[ProgressCallback],
        status_callback: Optional[StatusCallback],
        item_callback: Optional[ItemCallback],
    ) -> list[Path]:
        """Aplica la operación archivo por archivo; un fallo no detiene a los demás."""
        total = len(files)
        items: list[dict[str, Any]] = []
        outputs: list[Path] = []
        errors: list[Exception] = []
        shared_folder: Optional[Path] = None
        if operation in {"extract_images", "pdf_to_images"} and not params.get("group_by_file", True):
            name = self.file_manager.generate_filename("lote", "imagenes" if operation == "extract_images" else "paginas", ".x")[:-2]
            shared_folder = self._output_folder("image", name)
        if operation == "rename_by_content":
            check_rename(files, params)
            shared_folder = self._output_folder("pdf", "renombrados")

        def publish(index: int, item: dict[str, Any]) -> None:
            if item_callback:
                item_callback({"index": index, "total": total, "file": item["input"], **{key: value for key, value in item.items() if key != "input"}})

        for index, source in enumerate(files):
            token.raise_if_cancelled()
            item: dict[str, Any] = {"input": str(source), "status": "running", "output_files": [], "error": None}
            publish(index, item)

            def report_progress(value: int) -> None:
                done = (index + max(0, min(100, int(value))) / 100) / total
                self._report(progress_callback, 10 + int(done * 88))

            def report_status(message: str) -> None:
                prefix = f"({index + 1}/{total}) {source.name}: " if total > 1 else ""
                self._report_status(status_callback, prefix + message)

            try:
                signatures = self._signatures(source, str(params.get("password") or "")) if operation in self._REWRITES_PDF else []
                if operation == "rename_by_content":
                    produced, details = copy_renamed(source, files, params, shared_folder, token)
                else:
                    produced, details = self._process_file(source, operation, params, token, report_progress, report_status, shared_folder)
                # Una compresión que no reduce el archivo entrega una copia idéntica, con sus firmas.
                if signatures and produced and not (operation == "compress_pdf" and produced[0].read_bytes() == source.read_bytes()):
                    details = {**details, **removal_details(signatures)}
                token.raise_if_cancelled()
                item.update(status="completed", output_files=[str(path) for path in produced], **details)
                outputs.extend(produced)
                if total == 1:
                    metadata.update(details)
            except Exception as exc:  # noqa: BLE001 - el lote continúa y conserva cada error
                token.raise_if_cancelled()
                item.update(status="failed", error=str(exc))
                errors.append(exc)
                report_status(f"No se pudo procesar: {exc}")
            items.append(item)
            publish(index, item)
            report_progress(100)

        if len(errors) == total:
            if total == 1:
                raise errors[0]
            raise RuntimeError("No se pudo procesar ningún archivo.\n" + "\n".join(f"{Path(item['input']).name}: {item['error']}" for item in items))
        metadata.update({"items": items, "failed_count": len(errors), "completed_count": total - len(errors)})
        return outputs

    def _process_file(
        self,
        source: Path,
        operation: str,
        params: dict[str, Any],
        token: CancellationToken,
        report_progress: ProgressCallback,
        report_status: StatusCallback,
        shared_folder: Optional[Path],
    ) -> tuple[list[Path], dict[str, Any]]:
        """Procesa un archivo y devuelve sus resultados y detalles serializables."""
        if operation == "convert_video":
            container = str(params.get("container", "mp4")).strip().lower().lstrip(".")
            profile = str(params.get("profile", "compatible")).strip().lower()
            output = self._output("audio" if container in AUDIO_OUTPUT_CODECS else "video", source.stem, "convertido", f".{container}")
            result = self.video_converter.convert_video(
                source,
                output,
                container=container,
                profile=profile,
                progress_callback=report_progress,
                status_callback=report_status,
                cancellation_checker=lambda: token.is_cancelled,
            )
            return [result], {"container": container, "profile": profile}
        if operation == "split_pdf":
            folder = self._output_folder("pdf", f"{source.stem}_dividido")
            return self.pdf_processor.split_pdf(source, folder, int(params.get("pages_per_file") or 1), str(params.get("page_ranges") or "")), {}
        if operation == "compress_pdf":
            output = self._output("pdf", source.stem, "comprimido", ".pdf")
            result = self.pdf_processor.compress_pdf(source, output, str(params.get("compression", "balanced")))
            return [result], {"original_bytes": source.stat().st_size, "result_bytes": result.stat().st_size}
        if operation == "extract_text":
            output = self._output("text", source.stem, "texto", ".txt")
            text = self.pdf_processor.extract_text(source, output)
            return [output], {} if text.strip() else {"note": "El PDF no contiene texto seleccionable; puede estar escaneado."}
        if operation == "extract_images":
            folder = shared_folder or self._output_folder("image", f"{source.stem}_imagenes")
            found = self.pdf_processor.extract_images(
                source,
                folder,
                skip_duplicates=bool(params.get("skip_duplicates", True)),
                min_size=int(params.get("min_size") or 0),
            )
            return found, {"image_count": len(found), **({} if found else {"note": "No se encontraron imágenes incrustadas con estos ajustes."})}
        if operation == "add_watermark":
            output = self._output("pdf", source.stem, "marca_agua", ".pdf")
            return [self.pdf_processor.add_watermark(source, output, str(params["watermark_text"]).strip())], {}
        if operation == "pdf_to_word":
            output = self._output("word", source.stem, "convertido", ".docx")
            return [
                self.pdf_processor.pdf_to_word(
                    source,
                    output,
                    progress_callback=report_progress,
                    cancellation_token=token,
                    status_callback=report_status,
                )
            ], {}
        if operation == "pdf_to_images":
            folder = shared_folder or self._output_folder("image", f"{source.stem}_paginas")
            return self.image_processor.pdf_to_images(source, folder, dpi=int(params.get("dpi") or 200)), {}
        if operation == "resize_image":
            width, height = int(params["width"]), int(params["height"])
            output = self._output("image", source.stem, f"redimensionado_{width}x{height}", source.suffix)
            return [self.image_processor.resize_image(source, output, width, height)], {}
        if operation == "enhance_image":
            scale = int(params.get("scale", 4))
            output = self._output("image", source.stem, f"mejorada_x{scale}", ".png")
            return [
                self.image_processor.enhance_image(
                    source,
                    output,
                    scale=scale,
                    tile_size=int(params.get("tile_size", 256)),
                    progress_callback=report_progress,
                    cancellation_checker=lambda: token.is_cancelled,
                )
            ], {}
        if operation == "compress_image":
            quality = int(params.get("quality", 85))
            output = self._output("image", source.stem, f"comprimido_q{quality}", source.suffix)
            return [self.image_processor.compress_image(source, output, quality)], {}
        if operation == "convert_format":
            image_format = str(params["format"])
            extension = str(params.get("extension") or f".{image_format.lower()}")
            output = self._output("image", source.stem, "convertido", extension)
            return [self.image_processor.convert_format(source, output, image_format)], {}
        if operation == "audio_to_text":
            output = self._output("text", source.stem, "transcrito", ".txt")
            result = self.audio_processor.transcribe_audio(source, output, str(params.get("language", "es")), str(params.get("model", "base")))
            return [Path(result["output_path"])], {
                "text": result.get("text", ""),
                "language": result.get("language", params.get("language", "es")),
                "segments": result.get("segments", 0),
            }
        if operation == "ocr_pdf":
            output = self._output("pdf", source.stem, "ocr", ".pdf")
            report_status("Reconociendo texto…")
            details = PDFTools.ocr_pdf(source, output, str(params.get("ocr_language") or "auto"), bool(params.get("all_pages", False)), report_progress, token)
            if not details["words"]:
                details.setdefault("note", "No hay páginas escaneadas: el texto ya se puede seleccionar.")
                return [], details
            return [output], details
        if operation == "pdf_tables_to_excel":
            output = self._output("sheet", source.stem, "tablas", ".xlsx")
            details = PDFTools.tables_to_excel(source, output, report_progress, token)
            return ([output] if details["tables"] else []), details
        if operation == "protect_pdf":
            output = self._output("pdf", source.stem, "protegido", ".pdf")
            permissions = {name: bool(params.get(name, name == "allow_print")) for name in ("allow_print", "allow_copy", "allow_modify")}
            return [PDFTools.protect_pdf(source, output, str(params["password"]), **permissions)], {}
        if operation == "redact_personal_data":
            return redact_personal_data(source, lambda stem: self._output("pdf", stem, "sin_datos", ".pdf"), params, report_progress, token)
        if operation == "unlock_pdf":
            output = self._output("pdf", source.stem, "sin_clave", ".pdf")
            return [PDFTools.unlock_pdf(source, output, str(params["password"]))], {}
        if operation == "sign_pdf":
            output = self._output("pdf", source.stem, "firmado", ".pdf")
            try:
                result = pdf_signature.sign(source, output, self._signature_settings(params), signer=params["signer"])
            except pdf_signature.PasswordNeededError as exc:
                raise ValueError("Este PDF tiene contraseña. Ábrelo en el editor PDF para firmarlo.") from exc
            # El nombre de quien firma no se repite aquí: este detalle queda en el historial.
            return [output], {"signing": {"timestamped": result["timestamped"], "warnings": result["warnings"]}}
        if operation == "review_signatures":
            details = review_for_agent(source)
            return [], details if details["signatures"] else {**details, "note": "El PDF no tiene firmas digitales."}
        if operation == "edit_pdf":
            output = self._output("pdf", source.stem, "editado", ".pdf")
            details = PDFEditScript().apply(source, output, params["edits"], progress_callback=report_progress, cancellation_token=token)
            return [output], details
        raise ValueError(f"La operación «{operation}» aún no está implementada.")

    def _download_batch(
        self,
        urls: list[str],
        folder: Path,
        quality: str,
        container: str,
        token: CancellationToken,
        report_progress: ProgressCallback,
        report_status: StatusCallback,
    ) -> tuple[list[Path], list[dict[str, str]]]:
        folder.mkdir(parents=True, exist_ok=True)
        progress = [0] * len(urls)
        progress_lock = Lock()

        def download(entry: tuple[int, str]) -> tuple[Optional[Path], Optional[dict[str, str]]]:
            index, url = entry
            token.raise_if_cancelled()

            def update_progress(value: int) -> None:
                with progress_lock:
                    progress[index] = max(progress[index], min(100, int(value)))
                    report_progress(10 + int(89 * sum(progress) / (100 * len(urls))))

            def update_status(message: str) -> None:
                report_status(f"({index + 1}/{len(urls)}) {message}")

            try:
                with TemporaryDirectory(dir=folder) as workspace:
                    result = self.youtube_processor.download_video(
                        url,
                        Path(workspace),
                        quality=quality,
                        container=container,
                        progress_callback=update_progress,
                        status_callback=update_status,
                        cancellation_checker=lambda: token.is_cancelled,
                    )
                    token.raise_if_cancelled()
                    output = VideoDownloader.publish_download(Path(result["output_path"]), folder)
                return output, None
            except Exception as exc:
                token.raise_if_cancelled()
                update_status(f"No se pudo descargar {url}: {exc}")
                return None, {"url": url, "message": str(exc)}
            finally:
                update_progress(100)

        with ThreadPoolExecutor(max_workers=min(3, len(urls))) as executor:
            results = list(executor.map(download, enumerate(urls)))
        outputs = [path for path, _ in results if path is not None]
        errors = [error for _, error in results if error is not None]
        if not outputs:
            raise RuntimeError("\n".join(f"{error['url']}: {error['message']}" for error in errors))
        return outputs, errors

    @staticmethod
    def _report(callback: Optional[ProgressCallback], value: int) -> None:
        if callback:
            callback(value)

    @staticmethod
    def _report_status(callback: Optional[StatusCallback], message: str) -> None:
        if callback:
            callback(message)

    def _validate_audio_dependencies(self) -> None:
        missing = AudioProcessor.missing_dependencies()
        if missing:
            raise RuntimeError(
                "La transcripción requiere: " + ", ".join(missing) + ". "
                "Instala las dependencias o usa el instalador completo de Everend Utensils."
            )

    @staticmethod
    def _validate_video_dependencies() -> None:
        if not VideoConverter.dependency_status()["ok"]:
            raise RuntimeError(
                "La conversión de video requiere FFmpeg. Instala FFmpeg o ejecuta: pip install imageio-ffmpeg."
            )
