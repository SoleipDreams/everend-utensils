"""
Gestión de configuración y preferencias de usuario.
"""
import json
import base64
from pathlib import Path
from typing import Any, Optional
import os
import platform

try:
    from PySide6.QtCore import QSettings as _QtSettings
except (ImportError, OSError):  # El bridge empaquetado funciona sin cargar Qt.
    _QtSettings = None


class _JsonSettings:
    """Backend mínimo para el bridge headless cuando Qt no está disponible."""

    def __init__(self) -> None:
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        self._path = root / "Everend Utensils" / "settings.json"
        self._values: dict[str, Any] = {}
        try:
            self._values = json.loads(self._path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            self._values = {}

    def value(self, key: str, default: Any = None, type: Any = None) -> Any:
        value = self._values.get(key, default)
        if type is bool:
            if isinstance(value, str):
                return value.lower() in {"1", "true", "yes", "on"}
            return bool(value)
        if type is not None and value is not None:
            try:
                return type(value)
            except (TypeError, ValueError):
                return default
        return value

    def setValue(self, key: str, value: Any) -> None:
        if isinstance(value, bytes):
            value = {"__bytes__": base64.b64encode(value).decode("ascii")}
        self._values[key] = value
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._values, ensure_ascii=False, indent=2), encoding="utf-8")

    def sync(self) -> None:
        return None

    def clear(self) -> None:
        self._values.clear()
        try:
            self._path.unlink()
        except FileNotFoundError:
            pass


class Config:
    """Gestiona la configuración de la aplicación."""
    
    def __init__(self):
        """Inicializa el gestor de configuración."""
        self.settings = _QtSettings("SoleipDreams", "EverendUtensils") if _QtSettings else _JsonSettings()
        self._default_output = str(self._get_default_output_folder())
        self._default_quality = 85
        self._default_whisper_model = "base"
        self._default_whisper_language = "es"
    
    def get_output_folder(self) -> str:
        """Obtiene la carpeta de salida configurada."""
        return self.settings.value("output_folder", self._default_output)
    
    def set_output_folder(self, folder: str):
        """Establece la carpeta de salida."""
        self.settings.setValue("output_folder", folder)

    def get_create_output_subfolders(self) -> bool:
        """Indica si los resultados se separan en carpetas por tipo."""
        return bool(self.settings.value("create_output_subfolders", True, type=bool))

    def set_create_output_subfolders(self, enabled: bool):
        """Establece si los resultados se separan en carpetas por tipo."""
        self.settings.setValue("create_output_subfolders", bool(enabled))

    def get_mcp_http_enabled(self) -> bool:
        """Indica si se debe iniciar el endpoint MCP local junto con el motor."""
        return bool(self.settings.value("mcp_http_enabled", False, type=bool))

    def set_mcp_http_enabled(self, enabled: bool) -> None:
        self.settings.setValue("mcp_http_enabled", bool(enabled))

    def get_mcp_http_port(self) -> int:
        try:
            return int(self.settings.value("mcp_http_port", 8765))
        except (TypeError, ValueError):
            return 8765

    def set_mcp_http_port(self, port: int) -> None:
        if 1024 <= int(port) <= 65535:
            self.settings.setValue("mcp_http_port", int(port))

    @staticmethod
    def _get_default_output_folder() -> Path:
        """Devuelve una ruta escribible por el usuario en cada sistema."""
        home = Path.home()
        if platform.system() == "Windows":
            documents = Path(os.environ.get("USERPROFILE", home)) / "Documents"
        elif platform.system() == "Darwin":
            documents = home / "Documents"
        else:
            documents = home / "Documents"
        return documents / "Everend Utensils" / "Output"

    @staticmethod
    def get_cache_folder() -> Path:
        """Devuelve una carpeta local para modelos y archivos temporales."""
        if platform.system() == "Windows":
            root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        elif platform.system() == "Darwin":
            root = Path.home() / "Library" / "Caches"
        else:
            root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        folder = root / "Everend Utensils"
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    
    def get_last_input_folder(self) -> Optional[str]:
        """Obtiene la última carpeta de entrada utilizada."""
        return self.settings.value("last_input_folder", None)
    
    def set_last_input_folder(self, folder: str):
        """Establece la última carpeta de entrada utilizada."""
        self.settings.setValue("last_input_folder", folder)
    
    def get_default_quality(self) -> int:
        """Obtiene la calidad por defecto para compresión (1-100)."""
        return int(self.settings.value("default_quality", self._default_quality))
    
    def set_default_quality(self, quality: int):
        """Establece la calidad por defecto."""
        if 1 <= quality <= 100:
            self.settings.setValue("default_quality", quality)
    
    def get_default_dpi(self) -> int:
        """Obtiene el DPI por defecto para conversión PDF a imagen."""
        return int(self.settings.value("default_dpi", 200))
    
    def set_default_dpi(self, dpi: int):
        """Establece el DPI por defecto."""
        self.settings.setValue("default_dpi", dpi)
    
    def get_window_geometry(self) -> Optional[bytes]:
        """Obtiene la geometría de la ventana guardada."""
        return self.settings.value("window_geometry", None)
    
    def set_window_geometry(self, geometry: bytes):
        """Guarda la geometría de la ventana."""
        self.settings.setValue("window_geometry", geometry)
    
    def get_theme(self) -> str:
        """Obtiene el tema de la interfaz."""
        return self.settings.value("theme", "light")
    
    def set_theme(self, theme: str):
        """Establece el tema de la interfaz."""
        self.settings.setValue("theme", theme)
    
    def get_whisper_model(self) -> str:
        """Obtiene el modelo de Whisper a utilizar."""
        return self.settings.value("whisper_model", self._default_whisper_model)
    
    def set_whisper_model(self, model: str):
        """Establece el modelo de Whisper (tiny, base, small, medium, large)."""
        valid_models = ["tiny", "base", "small", "medium", "large"]
        if model in valid_models:
            self.settings.setValue("whisper_model", model)
    
    def get_whisper_language(self) -> str:
        """Obtiene el idioma por defecto para transcripción."""
        return self.settings.value("whisper_language", self._default_whisper_language)
    
    def set_whisper_language(self, language: str):
        """Establece el idioma por defecto para transcripción."""
        self.settings.setValue("whisper_language", language)
    
    def reset_to_defaults(self):
        """Restaura configuración a valores por defecto."""
        self.settings.clear()
