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
# HEIC se acepta para poder explicar cómo convertirlo cuando Pillow no lo abre.
SCAN_EXTENSIONS = frozenset({".jpg", ".jpeg", ".jfif", ".png", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".heif"})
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
            "Descarga videos o guarda solo su audio desde enlaces compatibles con yt-dlp.",
            frozenset(),
            0,
            0,
            ("url", "format", "quality"),
            "yt-dlp se instalará automáticamente si falta. Usa esta herramienta solo con contenido cuya descarga esté autorizada.",
        ),
        OperationDefinition(
            "convert_video",
            "Convertir video",
            "Video",
            "Convierte un video a otro formato, extrae su audio o prepara un MOV con ProRes 422 para editar.",
            VIDEO,
            1,
            None,
            ("container", "profile"),
            batch_mode="each",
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
        OperationDefinition("merge_pdfs", "Fusionar PDFs", "PDF", "Une varios PDF en un solo archivo, en el orden indicado.", PDF, 2, None, batch_mode="combine"),
        OperationDefinition("split_pdf", "Dividir PDF", "PDF", "Separa cada PDF por grupos de páginas o por rangos concretos.", PDF, 1, None, ("pages_per_file", "page_ranges"), batch_mode="each"),
        OperationDefinition("compress_pdf", "Comprimir PDF", "PDF", "Reduce el peso del PDF optimizando su estructura e imágenes.", PDF, 1, None, ("compression",), batch_mode="each"),
        OperationDefinition("extract_text", "Extraer texto", "PDF", "Guarda el texto de cada PDF en un archivo TXT.", PDF, 1, None, batch_mode="each"),
        OperationDefinition("extract_images", "Extraer imágenes", "PDF", "Extrae las imágenes incrustadas en uno o varios PDF.", PDF, 1, None, ("group_by_file", "skip_duplicates", "min_size"), batch_mode="each"),
        OperationDefinition("add_watermark", "Añadir marca de agua", "PDF", "Añade un texto diagonal a todas las páginas.", PDF, 1, None, ("watermark_text",), batch_mode="each"),
        OperationDefinition(
            "pdf_to_word",
            "PDF a Word",
            "PDF",
            "Convierte texto seleccionable y diseño a un DOCX editable; los PDF escaneados requieren OCR.",
            PDF,
            1,
            None,
            batch_mode="each",
        ),
        OperationDefinition("ocr_pdf", "Reconocer texto (OCR)", "PDF", "Hace buscables y copiables los PDF escaneados, sin cambiar su aspecto.", PDF, 1, None, ("ocr_language", "all_pages"), batch_mode="each"),
        OperationDefinition("pdf_tables_to_excel", "Tablas a Excel", "PDF", "Pasa las tablas de cada PDF a un libro de Excel, una por hoja.", PDF, 1, None, batch_mode="each"),
        OperationDefinition("compare_pdfs", "Comparar PDFs", "PDF", "Marca las diferencias entre dos versiones de un documento. El primer archivo es la versión anterior.", PDF, 2, 2, batch_mode="compare"),
        OperationDefinition("protect_pdf", "Proteger PDF", "PDF", "Pone una contraseña de apertura y limita lo que se puede hacer con la copia.", PDF, 1, None, ("password", "allow_print", "allow_copy", "allow_modify"), batch_mode="each"),
        OperationDefinition(
            "redact_personal_data",
            "Ocultar datos personales",
            "PDF",
            "Busca documentos de identidad, correos, teléfonos, cuentas, direcciones y las palabras que indiques, y los elimina de verdad en una copia. "
            "Puede pasar por alto algún dato: hay que revisar la copia.",
            PDF,
            1,
            None,
            ("confirm", "same_value", "categories", "include_possible", "private_words", "read_images", "ocr_language"),
            batch_mode="each",
            review=True,
        ),
        OperationDefinition("unlock_pdf", "Quitar contraseña", "PDF", "Crea una copia sin contraseña de un PDF cuya clave conoces.", PDF, 1, None, ("password",), batch_mode="each"),
        OperationDefinition(
            "review_signatures",
            "Revisar firmas",
            "PDF",
            "Muestra quién firmó cada PDF, cuándo y si el documento cambió después. No comprueba la identidad ni la validez legal, y no crea archivos.",
            PDF,
            1,
            None,
            batch_mode="each",
        ),
        OperationDefinition(
            "fill_series",
            "Rellenar en serie",
            "PDF",
            "Crea un documento por cada fila de una tabla (.xlsx o .csv) a partir de una plantilla PDF con campos de formulario o marcas como {{nombre}}.",
            PDF,
            1,
            1,
            ("table", "sheet", "matching", "rows", "name_pattern", "join"),
            review=True,
        ),
        OperationDefinition(
            "rename_by_content",
            "Ordenar y renombrar",
            "PDF",
            "Propone un nombre para cada PDF según su contenido (fecha, tipo, número y emisor) y crea copias con ese nombre. Los originales no cambian.",
            PDF,
            1,
            None,
            ("name_pattern", "folders", "names", "skip", "ocr_language"),
            batch_mode="each",
            review=True,
        ),
        OperationDefinition(
            "sign_pdf",
            "Firmar PDF",
            "PDF",
            "Firma una copia de cada PDF con tu certificado: un archivo, uno instalado en Windows, un DNIe o un token. Conserva las firmas que ya tenga.",
            PDF,
            1,
            None,
            ("certificate_source", "certificate_path", "certificate_id", "certificate_password", "visible", "stamp_page", "stamp_corner", "stamp_label", "signature_reason", "signature_location", "tsa_url"),
            batch_mode="each",
            person_only=True,
        ),
        OperationDefinition("pdf_to_images", "PDF a imágenes", "PDF", "Renderiza cada página del PDF como imagen.", PDF, 1, None, ("dpi", "group_by_file"), batch_mode="each"),
        OperationDefinition(
            "scan_photos",
            "Escanear con el celular",
            "PDF",
            "Convierte fotos de documentos en un PDF limpio: recorta la hoja, la endereza, quita las sombras y reconoce el texto. "
            "Si los bordes no están claros, usa la foto completa y lo avisa.",
            SCAN_EXTENSIONS,
            1,
            None,
            ("scan_mode", "page_size", "one_per_photo", "two_sided", "recognize_text", "ocr_language", "order", "photos"),
            batch_mode="combine",
            review=True,
        ),
        OperationDefinition("images_to_pdf", "Imágenes a PDF", "Imágenes", "Combina imágenes en un único PDF, en el orden indicado.", IMAGE, 1, None, batch_mode="combine"),
        OperationDefinition("resize_image", "Redimensionar imagen", "Imágenes", "Ajusta las imágenes a un tamaño máximo sin deformarlas.", IMAGE, 1, None, ("width", "height"), batch_mode="each"),
        OperationDefinition(
            "enhance_image",
            "Mejorar imagen con IA",
            "Imágenes",
            "Aumenta la resolución y recupera detalles con Real-ESRGAN.",
            IMAGE,
            1,
            None,
            ("scale", "tile_size"),
            "Descarga el runtime oficial de Real-ESRGAN en el primer uso.",
            batch_mode="each",
        ),
        OperationDefinition("compress_image", "Comprimir imagen", "Imágenes", "Guarda una copia con calidad configurable.", IMAGE, 1, None, ("quality",), batch_mode="each"),
        OperationDefinition("crop_image", "Recortar imagen", "Imágenes", "Recorta una región rectangular.", IMAGE, 1, 1, ("x", "y", "width", "height")),
        OperationDefinition("convert_format", "Convertir formato", "Imágenes", "Convierte las imágenes a otro formato.", IMAGE, 1, None, ("format",), batch_mode="each"),
        OperationDefinition(
            "audio_to_text",
            "Transcribir audio",
            "Audio",
            "Convierte una grabación a texto usando Whisper.",
            AUDIO,
            1,
            None,
            ("language",),
            batch_mode="each",
        ),
        OperationDefinition(
            "edit_pdf",
            "Editar PDF con instrucciones",
            "PDF",
            "Aplica una lista ordenada de ediciones a una copia del PDF: reemplazar, añadir, resaltar o censurar texto, "
            "insertar imágenes, rellenar formularios y organizar páginas.",
            PDF,
            1,
            None,
            ("edits",),
            batch_mode="each",
            agent_only=True,
        ),
    )

    @classmethod
    def all(cls) -> List[OperationDefinition]:
        return list(cls._operations)

    @classmethod
    def for_agents(cls) -> List[OperationDefinition]:
        """Lo que pueden usar una IA o un script."""
        return [definition for definition in cls._operations if definition.execution_mode == "batch" and not definition.person_only]

    @classmethod
    def require_person(cls, operation_id: str, from_person: bool) -> None:
        definition = cls.get(operation_id)
        if definition.person_only and not from_person:
            raise PermissionError(f"«{definition.label}» solo la puede hacer una persona, desde la aplicación Everend Utensils.")

    @classmethod
    def get(cls, operation_id: str) -> OperationDefinition:
        for definition in cls._operations:
            if definition.operation_id == operation_id:
                return definition
        raise KeyError(f"Operación desconocida: {operation_id}")

    @classmethod
    def compatible(cls, files: Iterable[Path]) -> List[OperationDefinition]:
        file_list = list(files)
        return [definition for definition in cls._operations if not definition.agent_only and not definition.person_only and definition.supports(file_list)]

    @classmethod
    def categories(cls, files: Iterable[Path]) -> List[str]:
        categories = []
        for definition in cls.compatible(files):
            if definition.category not in categories:
                categories.append(definition.category)
        return categories
