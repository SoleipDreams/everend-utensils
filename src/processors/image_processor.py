"""
Procesador de operaciones con imágenes.
Incluye: redimensionar, comprimir, convertir formatos, recortar, PDF a imagen.
"""
from pathlib import Path
from typing import Callable, List, Tuple, Optional
from PIL import Image, ImageFilter, ImageEnhance

from ..utils.file_manager import available_path


class ImageProcessor:
    """Procesador de operaciones con imágenes."""

    # Extensiones preferidas para formatos con varios alias.
    PREFERRED_EXTENSIONS = {
        'JPEG': '.jpg',
        'JPEG2000': '.jp2',
        'TIFF': '.tif',
        'TGA': '.tga',
        'ICNS': '.icns',
        'ICO': '.ico',
        'WEBP': '.webp',
    }

    @staticmethod
    def get_supported_output_formats() -> List[dict]:
        """Devuelve todos los formatos de salida escribibles por Pillow."""
        try:
            Image.init()
            registered = Image.registered_extensions()
            output_formats = {}
            for extension, image_format in registered.items():
                if image_format not in Image.SAVE or image_format in {'PDF', 'MPO'}:
                    continue
                extension = extension.lower()
                if not extension.startswith('.'):
                    continue
                output_formats.setdefault(image_format, extension)

            formats = []
            for image_format in sorted(output_formats):
                extension = ImageProcessor.PREFERRED_EXTENSIONS.get(image_format, output_formats[image_format])
                formats.append({
                    'format': image_format,
                    'extension': extension,
                    'label': f"{image_format} ({extension})",
                })
            return formats
        except Exception:
            return [
                {'format': 'PNG', 'extension': '.png', 'label': 'PNG (.png)'},
                {'format': 'JPEG', 'extension': '.jpg', 'label': 'JPEG (.jpg)'},
                {'format': 'WEBP', 'extension': '.webp', 'label': 'WEBP (.webp)'},
                {'format': 'BMP', 'extension': '.bmp', 'label': 'BMP (.bmp)'},
            ]

    @staticmethod
    def enhance_image(
        input_path: Path,
        output_path: Path,
        scale: int = 4,
        tile_size: int = 256,
        progress_callback: Optional[Callable[[int], None]] = None,
        cancellation_checker: Optional[Callable[[], bool]] = None,
    ) -> Path:
        """Mejora una imagen con Real-ESRGAN cargando la IA bajo demanda."""
        from .realesrgan_processor import RealESRGANProcessor

        return RealESRGANProcessor.enhance_image(
            input_path,
            output_path,
            scale=scale,
            tile_size=tile_size,
            progress_callback=progress_callback,
            cancellation_checker=cancellation_checker,
        )
    
    @staticmethod
    def resize_image(input_path: Path, output_path: Path, 
                     width: int, height: int, 
                     maintain_aspect: bool = True) -> Path:
        """
        Redimensiona una imagen.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen redimensionada
            width: Ancho deseado en píxeles
            height: Alto deseado en píxeles
            maintain_aspect: Mantener relación de aspecto
        
        Returns:
            Path de la imagen redimensionada
        """
        try:
            img = Image.open(input_path)
            
            if maintain_aspect:
                img.thumbnail((width, height), Image.Resampling.LANCZOS)
            else:
                img = img.resize((width, height), Image.Resampling.LANCZOS)
            
            img.save(output_path, quality=95, optimize=True)
            return output_path
        except Exception as e:
            raise Exception(f"Error al redimensionar imagen: {str(e)}")
    
    @staticmethod
    def compress_image(input_path: Path, output_path: Path, 
                      quality: int = 85) -> Path:
        """
        Comprime una imagen reduciendo su calidad.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen comprimida
            quality: Calidad (1-100, donde 100 es mejor calidad)
        
        Returns:
            Path de la imagen comprimida
        """
        try:
            img = Image.open(input_path)
            
            # JPEG no admite transparencia; en los demás formatos se conserva.
            if output_path.suffix.lower() in {'.jpg', '.jpeg', '.jpe', '.jfif'} and img.mode not in {'RGB', 'L', 'CMYK'}:
                img = img.convert('RGB')
            
            img.save(output_path, quality=quality, optimize=True)
            return output_path
        except Exception as e:
            raise Exception(f"Error al comprimir imagen: {str(e)}")
    
    @staticmethod
    def convert_format(input_path: Path, output_path: Path, 
                      target_format: str = 'PNG') -> Path:
        """
        Convierte una imagen a otro formato.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen convertida
            target_format: Formato de destino (PNG, JPEG, WEBP, etc.)
        
        Returns:
            Path de la imagen convertida
        """
        try:
            img = Image.open(input_path)
            target_format = target_format.upper()

            # JPEG y BMP no pueden conservar un canal alpha.
            if target_format in {'JPEG', 'JPG', 'BMP'} and img.mode in {'RGBA', 'LA', 'P'}:
                if 'transparency' in img.info or 'A' in img.mode:
                    rgba = img.convert('RGBA')
                    background = Image.new('RGB', rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.getchannel('A'))
                    img = background
                else:
                    img = img.convert('RGB')

            save_kwargs = {}
            if target_format in {'JPEG', 'JPEG2000', 'WEBP'}:
                save_kwargs['quality'] = 95
            if target_format in {'PNG', 'WEBP', 'TIFF'}:
                save_kwargs['optimize'] = True

            try:
                img.save(output_path, format=target_format, **save_kwargs)
            except (TypeError, OSError):
                # Algunos plugins de Pillow no aceptan optimize/quality.
                img.save(output_path, format=target_format)
            return output_path
        except Exception as e:
            raise Exception(f"Error al convertir formato: {str(e)}")
    
    @staticmethod
    def crop_image(input_path: Path, output_path: Path, 
                   x: int, y: int, width: int, height: int) -> Path:
        """
        Recorta una región rectangular de una imagen.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen recortada
            x: Coordenada X de inicio
            y: Coordenada Y de inicio
            width: Ancho del recorte
            height: Alto del recorte
        
        Returns:
            Path de la imagen recortada
        """
        try:
            img = Image.open(input_path)
            
            # Validar que el recorte esté dentro de los límites
            if x < 0 or y < 0 or x + width > img.width or y + height > img.height:
                raise ValueError("Las coordenadas de recorte están fuera de los límites de la imagen")
            
            cropped = img.crop((x, y, x + width, y + height))
            cropped.save(output_path, quality=95, optimize=True)
            return output_path
        except Exception as e:
            raise Exception(f"Error al recortar imagen: {str(e)}")
    
    @staticmethod
    def pdf_to_images(pdf_path: Path, output_folder: Path, 
                     dpi: int = 200, fmt: str = 'PNG') -> List[Path]:
        """
        Convierte páginas de un PDF en imágenes.
        
        Args:
            pdf_path: Ruta del archivo PDF
            output_folder: Carpeta donde guardar las imágenes
            dpi: Resolución (mayor = mejor calidad pero más pesado)
            fmt: Formato de imagen (PNG, JPEG)
        
        Returns:
            Lista de Paths de las imágenes generadas
        """
        try:
            output_folder.mkdir(parents=True, exist_ok=True)
            # PyMuPDF evita exigir Poppler instalado en el sistema Windows.
            import fitz

            document = fitz.open(str(pdf_path))
            if document.needs_pass:
                document.close()
                raise PermissionError("El PDF está protegido con contraseña. Usa antes «Quitar contraseña» para crear una copia sin ella.")
            scale = dpi / 72.0
            matrix = fitz.Matrix(scale, scale)
            output_files = []
            for i, page in enumerate(document):
                pixmap = page.get_pixmap(matrix=matrix, alpha=False)
                output_file = available_path(output_folder / f"{pdf_path.stem}_page_{i + 1}.{fmt.lower()}")
                pixmap.save(str(output_file))
                output_files.append(output_file)
            document.close()
            return output_files
        except Exception as e:
            raise Exception(f"Error al convertir PDF a imágenes: {str(e)}")
    
    @staticmethod
    def rotate_image(input_path: Path, output_path: Path, 
                    angle: int = 90) -> Path:
        """
        Rota una imagen.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen rotada
            angle: Ángulo de rotación en grados (90, 180, 270)
        
        Returns:
            Path de la imagen rotada
        """
        try:
            img = Image.open(input_path)
            
            # Rotar (PIL rota en sentido antihorario)
            rotated = img.rotate(-angle, expand=True)
            rotated.save(output_path, quality=95, optimize=True)
            return output_path
        except Exception as e:
            raise Exception(f"Error al rotar imagen: {str(e)}")
    
    @staticmethod
    def apply_filter(input_path: Path, output_path: Path, 
                    filter_type: str = 'BLUR') -> Path:
        """
        Aplica un filtro a una imagen.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen con filtro
            filter_type: Tipo de filtro (BLUR, SHARPEN, CONTOUR, DETAIL, etc.)
        
        Returns:
            Path de la imagen con filtro
        """
        try:
            img = Image.open(input_path)
            
            filter_map = {
                'BLUR': ImageFilter.BLUR,
                'SHARPEN': ImageFilter.SHARPEN,
                'CONTOUR': ImageFilter.CONTOUR,
                'DETAIL': ImageFilter.DETAIL,
                'EDGE_ENHANCE': ImageFilter.EDGE_ENHANCE,
                'SMOOTH': ImageFilter.SMOOTH,
            }
            
            if filter_type.upper() not in filter_map:
                raise ValueError(f"Filtro '{filter_type}' no reconocido")
            
            filtered = img.filter(filter_map[filter_type.upper()])
            filtered.save(output_path, quality=95, optimize=True)
            return output_path
        except Exception as e:
            raise Exception(f"Error al aplicar filtro: {str(e)}")
    
    @staticmethod
    def adjust_brightness(input_path: Path, output_path: Path, 
                         factor: float = 1.5) -> Path:
        """
        Ajusta el brillo de una imagen.
        
        Args:
            input_path: Ruta de la imagen original
            output_path: Ruta de la imagen ajustada
            factor: Factor de brillo (1.0 = sin cambio, >1.0 = más brillo, <1.0 = menos brillo)
        
        Returns:
            Path de la imagen ajustada
        """
        try:
            img = Image.open(input_path)
            enhancer = ImageEnhance.Brightness(img)
            enhanced = enhancer.enhance(factor)
            enhanced.save(output_path, quality=95, optimize=True)
            return output_path
        except Exception as e:
            raise Exception(f"Error al ajustar brillo: {str(e)}")
    
    @staticmethod
    def get_image_info(input_path: Path) -> dict:
        """
        Obtiene información de una imagen.
        
        Args:
            input_path: Ruta de la imagen
        
        Returns:
            Diccionario con información (tamaño, formato, modo, etc.)
        """
        try:
            img = Image.open(input_path)
            
            info = {
                'width': img.width,
                'height': img.height,
                'format': img.format,
                'mode': img.mode,
                'size_bytes': input_path.stat().st_size,
            }
            
            return info
        except Exception as e:
            raise Exception(f"Error al obtener información de imagen: {str(e)}")
