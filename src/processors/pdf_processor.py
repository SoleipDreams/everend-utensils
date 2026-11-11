"""
Procesador de operaciones con archivos PDF.
Incluye: fusión, división, compresión, extracción, marcas de agua, conversiones.
"""
import io
import logging
import os
import tempfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple
import pypdf
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
import fitz  # PyMuPDF


class PDFProcessor:
    """Procesador de operaciones con archivos PDF."""
    
    @staticmethod
    def merge_pdfs(input_paths: List[Path], output_path: Path) -> Path:
        """
        Fusiona múltiples archivos PDF en uno solo.
        
        Args:
            input_paths: Lista de rutas de PDFs a fusionar
            output_path: Ruta del PDF de salida
        
        Returns:
            Path del archivo fusionado
        """
        writer = PdfWriter()
        
        try:
            for pdf_path in input_paths:
                reader = PdfReader(str(pdf_path))
                for page in reader.pages:
                    writer.add_page(page)
            
            with open(output_path, 'wb') as output_file:
                writer.write(output_file)
            
            return output_path
        except Exception as e:
            raise Exception(f"Error al fusionar PDFs: {str(e)}")
    
    @staticmethod
    def split_pdf(input_path: Path, output_folder: Path, 
                  pages_per_file: Optional[int] = 1) -> List[Path]:
        """
        Divide un PDF en múltiples archivos.
        
        Args:
            input_path: Ruta del PDF a dividir
            output_folder: Carpeta donde guardar los archivos divididos
            pages_per_file: Páginas por archivo (1 = una página por archivo)
        
        Returns:
            Lista de Paths de los archivos generados
        """
        output_folder.mkdir(parents=True, exist_ok=True)
        reader = PdfReader(str(input_path))
        total_pages = len(reader.pages)
        output_files = []
        
        try:
            file_num = 1
            page_num = 0
            
            while page_num < total_pages:
                writer = PdfWriter()
                
                # Añadir páginas al archivo actual
                for _ in range(pages_per_file):
                    if page_num >= total_pages:
                        break
                    writer.add_page(reader.pages[page_num])
                    page_num += 1
                
                # Guardar archivo
                output_file = output_folder / f"{input_path.stem}_parte_{file_num}.pdf"
                with open(output_file, 'wb') as f:
                    writer.write(f)
                
                output_files.append(output_file)
                file_num += 1
            
            return output_files
        except Exception as e:
            raise Exception(f"Error al dividir PDF: {str(e)}")
    
    @staticmethod
    def compress_pdf(input_path: Path, output_path: Path, 
                     quality: str = 'medium') -> Path:
        """
        Comprime un PDF reduciendo calidad de imágenes.
        
        Args:
            input_path: Ruta del PDF a comprimir
            output_path: Ruta del PDF comprimido
            quality: 'low', 'medium', 'high'
        
        Returns:
            Path del archivo comprimido
        """
        reader = PdfReader(str(input_path))
        writer = PdfWriter()
        
        try:
            for page in reader.pages:
                writer.add_page(page)
            
            # Aplicar compresión
            for page in writer.pages:
                page.compress_content_streams()
            
            with open(output_path, 'wb') as f:
                writer.write(f)
            
            return output_path
        except Exception as e:
            raise Exception(f"Error al comprimir PDF: {str(e)}")
    
    @staticmethod
    def extract_text(input_path: Path, output_path: Optional[Path] = None) -> str:
        """
        Extrae todo el texto de un PDF.
        
        Args:
            input_path: Ruta del PDF
            output_path: Si se proporciona, guarda el texto en archivo
        
        Returns:
            Texto extraído
        """
        try:
            doc = fitz.open(str(input_path))
            text = ""
            
            for page in doc:
                text += page.get_text()
            
            doc.close()
            
            if output_path:
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write(text)
            
            return text
        except Exception as e:
            raise Exception(f"Error al extraer texto: {str(e)}")
    
    @staticmethod
    def extract_images(input_path: Path, output_folder: Path) -> List[Path]:
        """
        Extrae todas las imágenes de un PDF.
        
        Args:
            input_path: Ruta del PDF
            output_folder: Carpeta donde guardar las imágenes
        
        Returns:
            Lista de Paths de las imágenes extraídas
        """
        output_folder.mkdir(parents=True, exist_ok=True)
        extracted_images = []
        
        try:
            doc = fitz.open(str(input_path))
            
            for page_num in range(len(doc)):
                page = doc[page_num]
                image_list = page.get_images()
                
                for img_index, img in enumerate(image_list):
                    xref = img[0]
                    base_image = doc.extract_image(xref)
                    image_bytes = base_image["image"]
                    image_ext = base_image["ext"]

                    # PDFs often store transparency as a separate soft mask.
                    # Recombine it with the image and save as PNG to retain alpha.
                    smask_xref = int(base_image.get("smask", 0) or (img[1] if len(img) > 1 else 0))
                    if smask_xref > 0:
                        image_pixmap = fitz.Pixmap(doc, xref)
                        mask_pixmap = fitz.Pixmap(doc, smask_xref)
                        image_bytes = fitz.Pixmap(image_pixmap, mask_pixmap).tobytes("png")
                        image_ext = "png"

                    image_ext = PDFProcessor._detect_image_extension(image_bytes, image_ext)
                    
                    image_path = output_folder / f"{input_path.stem}_page{page_num + 1}_img{img_index + 1}.{image_ext}"
                    
                    with open(image_path, 'wb') as img_file:
                        img_file.write(image_bytes)
                    
                    extracted_images.append(image_path)
            
            doc.close()
            return extracted_images
        except Exception as e:
            raise Exception(f"Error al extraer imágenes: {str(e)}")

    @staticmethod
    def _detect_image_extension(image_bytes: bytes, fallback: str) -> str:
        """Prefer the image format encoded in the extracted bytes over PDF metadata."""
        try:
            from PIL import Image as PillowImage

            with PillowImage.open(io.BytesIO(image_bytes)) as image:
                detected_format = image.format
        except Exception:
            detected_format = None

        extensions = {
            "JPEG": "jpg",
            "PNG": "png",
            "GIF": "gif",
            "TIFF": "tiff",
            "BMP": "bmp",
            "WEBP": "webp",
            "ICO": "ico",
            "JPEG2000": "jp2",
        }
        fallback_extension = fallback.lower().lstrip(".")
        if fallback_extension == "jpeg":
            fallback_extension = "jpg"
        return extensions.get(detected_format or "", fallback_extension)
    
    @staticmethod
    def add_watermark(input_path: Path, output_path: Path, 
                      watermark_text: str, opacity: float = 0.3) -> Path:
        """
        Añade una marca de agua de texto a un PDF.
        
        Args:
            input_path: Ruta del PDF original
            output_path: Ruta del PDF con marca de agua
            watermark_text: Texto de la marca de agua
            opacity: Opacidad (0.0 a 1.0)
        
        Returns:
            Path del archivo con marca de agua
        """
        try:
            doc = fitz.open(str(input_path))
            
            for page in doc:
                # Obtener dimensiones de la página
                rect = page.rect
                
                # Añadir marca de agua diagonal en el centro
                text_writer = fitz.TextWriter(rect)
                
                # Calcular posición central
                fontsize = 50
                text_length = fitz.get_text_length(watermark_text, fontsize=fontsize)
                x = (rect.width - text_length) / 2
                y = rect.height / 2
                
                # Insertar texto
                page.insert_text(
                    (x, y),
                    watermark_text,
                    fontsize=fontsize,
                    rotate=45,
                    color=(0.5, 0.5, 0.5),
                    overlay=True
                )
            
            doc.save(str(output_path))
            doc.close()
            
            return output_path
        except Exception as e:
            raise Exception(f"Error al añadir marca de agua: {str(e)}")
    
    @staticmethod
    def add_image_to_pdf(input_path: Path, image_path: Path, 
                        output_path: Path, page_num: int = 0,
                        position: Tuple[int, int] = (100, 100)) -> Path:
        """
        Añade una imagen a una página específica del PDF.
        
        Args:
            input_path: Ruta del PDF original
            image_path: Ruta de la imagen a añadir
            output_path: Ruta del PDF resultante
            page_num: Número de página (0-indexed)
            position: Tupla (x, y) con la posición
        
        Returns:
            Path del archivo resultante
        """
        try:
            doc = fitz.open(str(input_path))
            
            if page_num >= len(doc):
                raise ValueError(f"Página {page_num} no existe. El PDF tiene {len(doc)} páginas.")
            
            page = doc[page_num]
            
            # Insertar imagen
            page.insert_image(
                fitz.Rect(position[0], position[1], position[0] + 200, position[1] + 200),
                filename=str(image_path)
            )
            
            doc.save(str(output_path))
            doc.close()
            
            return output_path
        except Exception as e:
            raise Exception(f"Error al añadir imagen: {str(e)}")
    
    @staticmethod
    def pdf_to_word(
        input_path: Path,
        output_path: Path,
        progress_callback: Optional[Callable[[int], None]] = None,
        cancellation_token=None,
        status_callback: Optional[Callable[[str], None]] = None,
    ) -> Path:
        """
        Convierte un PDF a documento Word (.docx).
        
        Args:
            input_path: Ruta del PDF
            output_path: Ruta del archivo DOCX
            progress_callback: Notifica el avance entre 0 y 100.
            cancellation_token: Detiene la conversión entre páginas.
            status_callback: Describe la etapa de conversión actual.
        
        Returns:
            Path del archivo convertido
        """
        converter = None
        temporary_output = None

        def report_progress(value: int) -> None:
            if progress_callback:
                progress_callback(max(0, min(100, int(value))))

        def report_status(message: str) -> None:
            if status_callback:
                status_callback(message)

        def check_cancelled() -> None:
            if cancellation_token:
                cancellation_token.raise_if_cancelled()

        try:
            from docx import Document
            from pdf2docx import Converter
            from pdf2docx.font.Fonts import Fonts
            from pdf2docx.page.RawPageFactory import RawPageFactory

            report_status("Abriendo el PDF…")
            check_cancelled()
            converter = Converter(str(input_path))
            converter.load_pages()
            settings = converter.default_settings
            pages = [page for page in converter.pages if not page.skip_parsing]
            if not pages:
                raise ValueError("El PDF no contiene páginas para convertir.")

            report_progress(3)
            report_status("Leyendo las fuentes del documento…")
            check_cancelled()
            fonts = Fonts.extract(converter.fitz_doc)

            raw_pages = []
            has_selectable_text = False
            total_pages = len(pages)
            for index, page in enumerate(pages, start=1):
                check_cancelled()
                report_status(f"Analizando página {index} de {total_pages}…")
                raw_page = RawPageFactory.create(
                    page_engine=converter.fitz_doc[page.id],
                    backend="PyMuPDF",
                )
                raw_page.restore(**settings)
                has_selectable_text = has_selectable_text or bool(raw_page.raw_text.strip())
                raw_page.clean_up(**settings)
                raw_page.process_font(fonts)
                page.width = raw_page.width
                page.height = raw_page.height
                page.float_images.reset().extend(raw_page.blocks.floating_image_blocks)
                raw_pages.append(raw_page)
                report_progress(3 + int(index * 37 / total_pages))

            if not has_selectable_text:
                raise ValueError(
                    "No se encontró texto seleccionable. Este PDF parece escaneado y requiere OCR "
                    "para generar un Word editable."
                )

            check_cancelled()
            report_status("Reconociendo columnas y estructura…")
            type(converter.pages)._parse_document(raw_pages)
            for index, (page, raw_page) in enumerate(zip(pages, raw_pages), start=1):
                check_cancelled()
                page.margin = raw_page.calculate_margin(**settings)
                page.sections.extend(raw_page.parse_section(**settings))
                report_progress(40 + int(index * 10 / total_pages))

            parsed_pages = []
            for index, page in enumerate(pages, start=1):
                check_cancelled()
                report_status(f"Convirtiendo texto y elementos de la página {index} de {total_pages}…")
                try:
                    page.parse(**settings)
                    parsed_pages.append(page)
                except Exception as page_error:
                    if settings["raw_exceptions"] or settings["debug"] or not settings["ignore_page_error"]:
                        raise RuntimeError(f"Error al analizar la página {page.id + 1}: {page_error}") from page_error
                    logging.getLogger(__name__).error(
                        "Se omitió la página %s por un error de conversión: %s",
                        page.id + 1,
                        page_error,
                    )
                report_progress(50 + int(index * 35 / total_pages))

            check_cancelled()
            if not parsed_pages:
                raise ValueError("No se pudo convertir ninguna página del PDF.")

            report_status("Generando el documento Word editable…")
            document = Document()
            for index, page in enumerate(parsed_pages, start=1):
                check_cancelled()
                try:
                    page.make_docx(document)
                except Exception as page_error:
                    if settings["raw_exceptions"] or settings["debug"] or not settings["ignore_page_error"]:
                        raise RuntimeError(f"Error al generar la página {page.id + 1}: {page_error}") from page_error
                    logging.getLogger(__name__).error(
                        "Se omitió la página %s al crear el DOCX: %s",
                        page.id + 1,
                        page_error,
                    )
                report_progress(85 + int(index * 10 / len(parsed_pages)))

            check_cancelled()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary_name = tempfile.mkstemp(
                prefix=f".{output_path.stem}_",
                suffix=".docx",
                dir=str(output_path.parent),
            )
            os.close(handle)
            temporary_output = Path(temporary_name)
            report_status("Guardando el archivo DOCX…")
            document.save(str(temporary_output))
            check_cancelled()
            temporary_output.replace(output_path)
            temporary_output = None
            report_progress(100)
            report_status("Conversión completada.")
            return output_path
        except Exception as e:
            raise Exception(f"Error al convertir PDF a Word: {str(e)}") from e
        finally:
            if converter is not None:
                converter.close()
            if temporary_output is not None:
                temporary_output.unlink(missing_ok=True)
    
    @staticmethod
    def images_to_pdf(image_paths: List[Path], output_path: Path) -> Path:
        """
        Convierte múltiples imágenes en un PDF.
        
        Args:
            image_paths: Lista de rutas de imágenes
            output_path: Ruta del PDF de salida
        
        Returns:
            Path del PDF creado
        """
        try:
            import img2pdf
            
            with open(output_path, 'wb') as f:
                f.write(img2pdf.convert([str(p) for p in image_paths]))
            
            return output_path
        except Exception as e:
            raise Exception(f"Error al convertir imágenes a PDF: {str(e)}")
