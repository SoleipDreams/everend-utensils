"""Servicio de aplicación para ejecutar operaciones sin depender de Qt."""

from pathlib import Path
from typing import Callable, List, Optional

from .models import CancellationToken, OperationRequest, OperationResult, ProgressCallback
from .operation_registry import OperationRegistry
from ..processors.audio_processor import AudioProcessor
from ..processors.image_processor import ImageProcessor
from ..processors.pdf_processor import PDFProcessor
from ..utils.file_manager import OutputManager as FileManager


class OperationService:
    """Orquesta procesadores, rutas de salida y validaciones de una operación."""

    def __init__(
        self,
        file_manager: FileManager,
        pdf_processor: Optional[PDFProcessor] = None,
        image_processor: Optional[ImageProcessor] = None,
        audio_processor: Optional[AudioProcessor] = None,
    ) -> None:
        self.file_manager = file_manager
        self.pdf_processor = pdf_processor or PDFProcessor()
        self.image_processor = image_processor or ImageProcessor()
        self.audio_processor = audio_processor or AudioProcessor()

    def run(
        self,
        request: OperationRequest,
        progress_callback: Optional[ProgressCallback] = None,
        cancellation_token: Optional[CancellationToken] = None,
    ) -> OperationResult:
        token = cancellation_token or CancellationToken()
        definition = OperationRegistry.get(request.operation_id)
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

        output_root = Path(request.output_folder or self.file_manager.base_output)
        output_root.mkdir(parents=True, exist_ok=True)
        self._report(progress_callback, 10)
        token.raise_if_cancelled()

        operation = request.operation_id
        params = request.parameters
        outputs: List[Path]
        metadata = {"operation_id": operation, "label": definition.label}

        if operation == "merge_pdfs":
            output = self.file_manager.get_output_path("pdf", self.file_manager.generate_filename(files[0].stem, "fusionado", ".pdf"))
            outputs = [self.pdf_processor.merge_pdfs(files, output)]
        elif operation == "split_pdf":
            folder = self.file_manager.get_output_directory("pdf")
            if self.file_manager.create_subfolders:
                folder = folder / f"{files[0].stem}_dividido"
            outputs = self.pdf_processor.split_pdf(files[0], folder, int(params.get("pages_per_file", 1)))
        elif operation == "compress_pdf":
            output = self.file_manager.get_output_path("pdf", self.file_manager.generate_filename(files[0].stem, "comprimido", ".pdf"))
            outputs = [self.pdf_processor.compress_pdf(files[0], output)]
        elif operation == "extract_text":
            output = self.file_manager.get_output_path("text", self.file_manager.generate_filename(files[0].stem, "texto", ".txt"))
            self.pdf_processor.extract_text(files[0], output)
            outputs = [output]
        elif operation == "extract_images":
            folder = self.file_manager.get_output_directory("image")
            if self.file_manager.create_subfolders:
                folder = folder / f"{files[0].stem}_imagenes"
            outputs = self.pdf_processor.extract_images(files[0], folder)
        elif operation == "add_watermark":
            text = str(params.get("watermark_text", "")).strip()
            if not text:
                raise ValueError("Escribe el texto de la marca de agua antes de continuar.")
            output = self.file_manager.get_output_path("pdf", self.file_manager.generate_filename(files[0].stem, "marca_agua", ".pdf"))
            outputs = [self.pdf_processor.add_watermark(files[0], output, text)]
        elif operation == "pdf_to_word":
            output = self.file_manager.get_output_path("word", self.file_manager.generate_filename(files[0].stem, "convertido", ".docx"))
            outputs = [self.pdf_processor.pdf_to_word(files[0], output)]
        elif operation == "pdf_to_images":
            folder = self.file_manager.get_output_directory("image")
            if self.file_manager.create_subfolders:
                folder = folder / f"{files[0].stem}_paginas"
            outputs = self.image_processor.pdf_to_images(files[0], folder)
        elif operation == "images_to_pdf":
            output = self.file_manager.get_output_path("pdf", self.file_manager.generate_filename("imagenes", "pdf", ".pdf"))
            outputs = [self.pdf_processor.images_to_pdf(files, output)]
        elif operation == "resize_image":
            output = self.file_manager.get_output_path("image", self.file_manager.generate_filename(files[0].stem, f"redimensionado_{params['width']}x{params['height']}", files[0].suffix))
            outputs = [self.image_processor.resize_image(files[0], output, int(params["width"]), int(params["height"]))]
        elif operation == "compress_image":
            output = self.file_manager.get_output_path("image", self.file_manager.generate_filename(files[0].stem, f"comprimido_q{params['quality']}", files[0].suffix))
            outputs = [self.image_processor.compress_image(files[0], output, int(params["quality"]))]
        elif operation == "crop_image":
            output = self.file_manager.get_output_path("image", self.file_manager.generate_filename(files[0].stem, "recortado", files[0].suffix))
            outputs = [self.image_processor.crop_image(files[0], output, int(params["x"]), int(params["y"]), int(params["width"]), int(params["height"]))]
        elif operation == "convert_format":
            image_format = str(params["format"])
            extension = str(params.get("extension", f".{image_format.lower()}"))
            output = self.file_manager.get_output_path("image", self.file_manager.generate_filename(files[0].stem, "convertido", extension))
            outputs = [self.image_processor.convert_format(files[0], output, image_format)]
        elif operation == "audio_to_text":
            output = self.file_manager.get_output_path("text", self.file_manager.generate_filename(files[0].stem, "transcrito", ".txt"))
            result = self.audio_processor.transcribe_audio(files[0], output, str(params.get("language", "es")), str(params.get("model", "base")))
            outputs = [Path(result["output_path"])]
            metadata.update({
                "text": result.get("text", ""),
                "language": result.get("language", params.get("language", "es")),
                "segments": result.get("segments", 0),
            })
        else:
            raise ValueError(f"La operación «{operation}» aún no está implementada.")

        token.raise_if_cancelled()
        self._report(progress_callback, 100)
        return OperationResult(outputs, metadata)

    @staticmethod
    def _report(callback: Optional[ProgressCallback], value: int) -> None:
        if callback:
            callback(value)

    def _validate_audio_dependencies(self) -> None:
        missing = AudioProcessor.missing_dependencies()
        if missing:
            raise RuntimeError(
                "La transcripción requiere: " + ", ".join(missing) + ". "
                "Instala las dependencias o usa el instalador completo de Everend Utensils."
            )
