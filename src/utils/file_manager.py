"""
Gestor de archivos y carpetas de salida.
Maneja la organización de archivos procesados con nomenclatura automática.
"""
import re
import os
from pathlib import Path
from datetime import datetime
from typing import Optional


def available_path(path: Path) -> Path:
    """Devuelve una ruta libre añadiendo _2, _3… para no sobrescribir resultados."""
    candidate = path
    index = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        index += 1
    return candidate


def available_folder(path: Path) -> Path:
    """Como available_path, pero respeta los puntos del nombre y reutiliza carpetas vacías."""
    candidate = path
    index = 2
    while candidate.exists() and (not candidate.is_dir() or any(candidate.iterdir())):
        candidate = path.with_name(f"{path.name}_{index}")
        index += 1
    return candidate


class OutputManager:
    """Gestiona la organización de archivos de salida."""
    
    def __init__(self, base_output: str = "output", create_subfolders: bool = True):
        """
        Inicializa el gestor de salida.
        
        Args:
            base_output: Ruta base para carpeta de salida
            create_subfolders: Si es True, organiza los resultados por tipo.
        """
        self.base_output = Path(base_output).expanduser()
        self.base_output.mkdir(parents=True, exist_ok=True)
        
        self.create_subfolders = create_subfolders
        folder_map = {
            'pdf': self.base_output / "PDFs",
            'word': self.base_output / "Words",
            'image': self.base_output / "Images",
            'text': self.base_output / "Texts",
            'video': self.base_output / "Videos",
            'audio': self.base_output / "Audio",
            'sheet': self.base_output / "Sheets",
        }
        self.folders = folder_map if create_subfolders else {}

        if create_subfolders:
            for folder in self.folders.values():
                folder.mkdir(parents=True, exist_ok=True)
    
    def generate_filename(self, original_name: str, operation: str, extension: str) -> str:
        """
        Genera nombre de archivo único con timestamp.
        
        Args:
            original_name: Nombre del archivo original (sin extensión)
            operation: Nombre de la operación realizada
            extension: Extensión del archivo (con punto, ej: '.pdf')
        
        Returns:
            Nombre de archivo con formato: YYYYMMDD_HHMMSS_nombreoriginal_operacion.ext
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Limpiar nombre original de caracteres especiales
        clean_name = "".join(c for c in original_name if c.isalnum() or c in (' ', '-', '_')).strip()
        clean_name = clean_name.replace(' ', '_')
        
        # Limpiar operación
        clean_operation = operation.replace(' ', '_').lower()
        
        # Asegurar que la extensión empiece con punto
        if not extension.startswith('.'):
            extension = f'.{extension}'
        
        # Al volver a procesar un resultado, la fecha anterior se reemplaza en lugar de acumularse.
        clean_name = re.sub(r"^(?:\d{8}_\d{6}_)+(?=.)", "", clean_name)
        return f"{timestamp}_{clean_name}_{clean_operation}{extension}"
    
    def get_output_path(self, file_type: str, filename: str) -> Path:
        """
        Obtiene la ruta completa de salida según el tipo de archivo.
        
        Args:
            file_type: Tipo de archivo ('pdf', 'word', 'image', 'text')
            filename: Nombre del archivo
        
        Returns:
            Path completo donde guardar el archivo
        """
        if not self.create_subfolders or file_type.lower() not in self.folders:
            # Por defecto usar carpeta base
            return self.base_output / filename
        
        return self.folders[file_type.lower()] / filename

    def get_output_directory(self, file_type: str) -> Path:
        """Obtiene la carpeta de destino para operaciones con varios archivos."""
        if not self.create_subfolders:
            return self.base_output
        return self.folders.get(file_type.lower(), self.base_output)
    
    def save_file(self, source_path: Path, file_type: str, operation: str) -> Path:
        """
        Guarda un archivo procesado en la carpeta correspondiente.
        
        Args:
            source_path: Ruta del archivo procesado (temporal)
            file_type: Tipo de archivo ('pdf', 'word', 'image', 'text')
            operation: Operación realizada
        
        Returns:
            Path del archivo guardado
        """
        original_name = source_path.stem
        extension = source_path.suffix
        
        new_filename = self.generate_filename(original_name, operation, extension)
        output_path = self.get_output_path(file_type, new_filename)
        
        # Mover o copiar el archivo
        if source_path.exists():
            import shutil
            shutil.copy2(source_path, output_path)
        
        return output_path
    
    def open_output_folder(self):
        """Abre la carpeta de salida en el explorador del sistema."""
        import subprocess
        import platform
        
        system = platform.system()
        
        if system == 'Windows':
            os.startfile(str(self.base_output))
        elif system == 'Darwin':  # macOS
            subprocess.run(['open', str(self.base_output)])
        else:  # Linux
            subprocess.run(['xdg-open', str(self.base_output)])

    @staticmethod
    def open_path(path: Path) -> None:
        """Abre un archivo o carpeta con la aplicación predeterminada."""
        import subprocess
        import platform

        path = Path(path)
        if platform.system() == "Windows":
            os.startfile(str(path))
        elif platform.system() == "Darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    
    def clear_output(self, file_type: Optional[str] = None):
        """
        Limpia archivos de la carpeta de salida.
        
        Args:
            file_type: Si se especifica, solo limpia ese tipo. Si es None, limpia todo.
        """
        import shutil
        
        if not self.create_subfolders:
            for item in self.base_output.iterdir():
                if item.is_file():
                    item.unlink()
        elif file_type and file_type.lower() in self.folders:
            folder = self.folders[file_type.lower()]
            for item in folder.iterdir():
                if item.is_file():
                    item.unlink()
        else:
            # Limpiar todas las carpetas
            for folder in self.folders.values():
                for item in folder.iterdir():
                    if item.is_file():
                        item.unlink()
    
    def get_output_stats(self) -> dict:
        """
        Obtiene estadísticas de la carpeta de salida.
        
        Returns:
            Diccionario con cantidad de archivos por tipo
        """
        if not self.create_subfolders:
            return {"base": len([item for item in self.base_output.iterdir() if item.is_file()])}

        stats = {}
        for file_type, folder in self.folders.items():
            stats[file_type] = len(list(folder.glob('*')))
        return stats
