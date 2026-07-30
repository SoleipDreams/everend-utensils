"""
Procesador de operaciones con archivos PDF.
Incluye: fusión, división, compresión, extracción, marcas de agua, conversiones.
"""
import io
from pathlib import Path
from typing import List, Optional, Tuple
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
                    
                    image_path = output_folder / f"{input_path.stem}_page{page_num + 1}_img{img_index + 1}.{image_ext}"
                    
                    with open(image_path, 'wb') as img_file:
                        img_file.write(image_bytes)
                    
                    extracted_images.append(image_path)
            
            doc.close()
            return extracted_images
        except Exception as e:
            raise Exception(f"Error al extraer imágenes: {str(e)}")
    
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
    def pdf_to_word(input_path: Path, output_path: Path) -> Path:
        """
        Convierte un PDF a documento Word (.docx).
        
        Args:
            input_path: Ruta del PDF
            output_path: Ruta del archivo DOCX
        
        Returns:
            Path del archivo convertido
        """
        try:
            from pdf2docx import Converter
            
            cv = Converter(str(input_path))
            cv.convert(str(output_path))
            cv.close()
            
            return output_path
        except Exception as e:
            raise Exception(f"Error al convertir PDF a Word: {str(e)}")
    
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
