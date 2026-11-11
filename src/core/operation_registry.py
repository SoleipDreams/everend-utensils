"""Catálogo de operaciones disponibles y sus reglas de compatibilidad."""

from pathlib import Path
from typing import FrozenSet, Iterable, List, Optional

try:
    from PIL import Image
except ImportError:  # pragma: no cover - la dependencia forma parte de requirements.txt
    Image = None

from .models import OperationDefinition


PDF = frozenset({".pdf"})


def _image_extensions() -> FrozenSet[str]:
    """Obtiene extensiones de imagen que Pillow puede abrir en este entorno."""
    fallback = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tiff", ".tif"}
    if Image is None:
        return frozenset(fallback)
    try:
        Image.init()
        return frozenset(
            extension.lower()
            for extension, image_format in Image.registered_extensions().items()
            if image_format in Image.OPEN
        )
    except Exception:
        return frozenset(fallback)


IMAGE = _image_extensions()
AUDIO = frozenset({".mp3", ".wav", ".opus", ".ogg", ".m4a", ".aac", ".flac", ".wma"})
VIDEO = frozenset({
    ".3g2", ".3gp", ".asf", ".avi", ".divx", ".dv", ".f4v", ".flv", ".h264", ".hevc",
    ".m2ts", ".m2v", ".m4v", ".mkv", ".mov", ".mp4", ".mpe", ".mpeg", ".mpg", ".mts",
    ".mxf", ".ogv", ".rm", ".rmvb", ".roq", ".ts", ".vob", ".webm", ".wmv",
})


class OperationRegistry:
    """Registro central que evita duplicar reglas en cada widget."""

    _operations = (
        OperationDefinition(
            "youtube_download",
            "Descargar video",
            "Video",
            "Descarga un video individual desde un proveedor compatible con yt-dlp en MP4 o WebM.",
            frozenset(),
            0,
            0,
            ("url", "quality", "format"),
            "yt-dlp se instalará automáticamente si falta. Usa esta herramienta solo con contenido cuya descarga esté autorizada.",
        ),
        OperationDefinition(
            "convert_video",
            "Convertir video",
            "Video",
            "Convierte a MP4, MOV, MKV, WebM o AVI; usa ProRes 422 en MOV para facilitar la edición.",
            VIDEO,
            1,
            None,
            ("container", "profile"),
        ),
        OperationDefinition(
            "pdf_editor",
            "Editor PDF",
            "PDF",
            "Edita visualmente texto, imágenes, anotaciones, formularios y páginas.",
            PDF,
            1,
            1,
            (),
            "",
            "editor",
        ),
        OperationDefinition("merge_pdfs", "Fusionar PDFs", "PDF", "Une varios PDF en un solo archivo.", PDF, 2, None),
        OperationDefinition("split_pdf", "Dividir PDF", "PDF", "Crea un archivo por página o por grupo de páginas.", PDF, 1, 1, ("pages_per_file",)),
        OperationDefinition("compress_pdf", "Comprimir PDF", "PDF", "Reduce el contenido comprimible del PDF.", PDF),
        OperationDefinition("extract_text", "Extraer texto", "PDF", "Guarda el texto del PDF en un archivo TXT.", PDF),
        OperationDefinition("extract_images", "Extraer imágenes", "PDF", "Extrae las imágenes incrustadas en el PDF.", PDF),
        OperationDefinition("add_watermark", "Añadir marca de agua", "PDF", "Añade un texto diagonal a todas las páginas.", PDF, 1, 1, ("watermark_text",)),
        OperationDefinition(
            "pdf_to_word",
            "PDF a Word",
            "PDF",
            "Convierte texto seleccionable y diseño a un DOCX editable; los PDF escaneados requieren OCR.",
            PDF,
        ),
        OperationDefinition("pdf_to_images", "PDF a imágenes", "PDF", "Renderiza cada página del PDF como imagen.", PDF),
        OperationDefinition("images_to_pdf", "Imágenes a PDF", "Imágenes", "Combina imágenes en un único PDF.", IMAGE, 1, None),
        OperationDefinition("resize_image", "Redimensionar imagen", "Imágenes", "Cambia el tamaño de una imagen.", IMAGE, 1, 1, ("width", "height")),
        OperationDefinition(
            "enhance_image",
            "Mejorar imagen con IA",
            "Imágenes",
            "Aumenta la resolución y recupera detalles con Real-ESRGAN.",
            IMAGE,
            1,
            1,
            ("scale", "tile_size"),
            "Descarga el runtime oficial de Real-ESRGAN en el primer uso.",
        ),
        OperationDefinition("compress_image", "Comprimir imagen", "Imágenes", "Guarda una copia con calidad configurable.", IMAGE, 1, 1, ("quality",)),
        OperationDefinition("crop_image", "Recortar imagen", "Imágenes", "Recorta una región rectangular.", IMAGE, 1, 1, ("x", "y", "width", "height")),
        OperationDefinition("convert_format", "Convertir formato", "Imágenes", "Convierte la imagen a otro formato.", IMAGE, 1, 1, ("format",)),
        OperationDefinition(
            "audio_to_text",
            "Transcribir audio",
            "Audio",
            "Convierte una grabación a texto usando Whisper.",
            AUDIO,
            1,
            1,
            ("language",),
        ),
    )

    @classmethod
    def all(cls) -> List[OperationDefinition]:
        return list(cls._operations)

    @classmethod
    def get(cls, operation_id: str) -> OperationDefinition:
        for definition in cls._operations:
            if definition.operation_id == operation_id:
                return definition
        raise KeyError(f"Operación desconocida: {operation_id}")

    @classmethod
    def compatible(cls, files: Iterable[Path]) -> List[OperationDefinition]:
        file_list = list(files)
        return [definition for definition in cls._operations if definition.supports(file_list)]

    @classmethod
    def categories(cls, files: Iterable[Path]) -> List[str]:
        categories = []
        for definition in cls.compatible(files):
            if definition.category not in categories:
                categories.append(definition.category)
        return categories
