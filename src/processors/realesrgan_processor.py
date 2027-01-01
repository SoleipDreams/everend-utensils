"""Super-resolución local con el runtime portátil oficial de Real-ESRGAN.

El runtime NCNN/Vulkan se descarga bajo demanda y se guarda en una caché de
usuario. Esto evita convertir PyTorch y BasicSR en dependencias obligatorias
del instalador de Everend, especialmente en Windows y Python 3.13.
"""

from __future__ import annotations

import os
import platform
import shutil
import stat
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional


ProgressCallback = Callable[[int], None]
CancellationChecker = Callable[[], bool]


class RealESRGANProcessor:
    """Adaptador del ejecutable portable Real-ESRGAN NCNN/Vulkan."""

    RUNTIME_VERSION = "v0.2.5.0"
    MODEL_NAME = "realesrgan-x4plus"
    MODEL_SCALE = 4  # El único que admite el modelo: con otro, el ejecutable descoloca las teselas.
    RUNTIME_URLS = {
        "Windows": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip",
        "Linux": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-ubuntu.zip",
        "Darwin": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip",
    }

    @classmethod
    def dependency_status(cls) -> dict[str, object]:
        """Devuelve el estado del runtime portable y sus modelos."""
        binary = cls.binary_path()
        models = cls.models_path()
        installed = binary.exists() and models.exists()
        return {
            "installed": installed,
            "missing": [] if installed else ["realesrgan-ncnn-vulkan"],
            "runtime_path": str(binary),
            "model_downloaded": models.exists(),
        }

    @classmethod
    def enhance_image(
        cls,
        input_path: Path,
        output_path: Path,
        scale: int = 4,
        tile_size: int = 256,
        progress_callback: Optional[ProgressCallback] = None,
        cancellation_checker: Optional[CancellationChecker] = None,
    ) -> Path:
        """Aumenta la resolución de una imagen usando RealESRGAN_x4plus."""
        if scale not in {2, 3, 4}:
            raise ValueError("La escala de Real-ESRGAN debe ser 2, 3 o 4.")
        if tile_size < 0 or (0 < tile_size < 32) or tile_size > 4096:
            raise ValueError("El tamaño de tesela debe ser 0 o estar entre 32 y 4096.")

        source = Path(input_path).expanduser()
        if not source.exists():
            raise FileNotFoundError(f"No se encontró la imagen: {source}")
        source = source.resolve()

        cls._report(progress_callback, 5)
        binary, models = cls._ensure_runtime(progress_callback)
        cls._report(progress_callback, 45)

        destination = Path(output_path).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        command = [
            str(binary),
            "-i",
            str(source),
            "-o",
            str(destination),
            "-m",
            "models",
            "-n",
            cls.MODEL_NAME,
            "-s",
            str(cls.MODEL_SCALE),
            "-t",
            str(tile_size),
            "-f",
            "png",
        ]

        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(binary.parent),
            )
            while True:
                try:
                    process_output, _ = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if cancellation_checker and cancellation_checker():
                        process.kill()
                        process.communicate()
                        raise RuntimeError("La operación fue cancelada por el usuario.")
        except OSError as exc:
            raise RuntimeError(
                "No se pudo iniciar el runtime de Real-ESRGAN. Comprueba que Vulkan "
                "esté disponible en el sistema."
            ) from exc

        if process.returncode != 0:
            details = (process_output or "").strip()
            if len(details) > 800:
                details = details[-800:]
            suffix = f" Detalle: {details}" if details else ""
            raise RuntimeError(f"Real-ESRGAN no pudo procesar la imagen.{suffix}")
        if not destination.exists():
            raise RuntimeError("Real-ESRGAN terminó sin generar el archivo de salida.")
        if scale != cls.MODEL_SCALE:
            cls._reduce(source, destination, scale)

        cls._report(progress_callback, 100)
        return destination

    @staticmethod
    def _reduce(source: Path, destination: Path, scale: int) -> None:
        """Lleva el resultado ×4 a la escala pedida."""
        from PIL import Image
        from PIL.PngImagePlugin import PngImageFile

        with Image.open(source) as original:
            size = (original.width * scale, original.height * scale)
        # Sin ``Image.open``: su límite de tamaño rechazaría la ampliación ×4 de una foto normal.
        with PngImageFile(destination) as enlarged:
            reduced = enlarged.resize(size, Image.Resampling.LANCZOS)
        reduced.save(destination, "PNG")

    @classmethod
    def model_path(cls) -> Path:
        """Devuelve el directorio de caché del runtime y sus modelos."""
        return cls.runtime_path()

    @classmethod
    def runtime_path(cls) -> Path:
        configured = os.environ.get("EVEREND_MODELS_DIR")
        if configured:
            return Path(configured).expanduser() / "realesrgan-ncnn-vulkan"

        if os.name == "nt":
            # Python distribuido desde Microsoft Store puede virtualizar
            # AppData\Local; el ejecutable Vulkan no ve esa redirección.
            return Path.home() / "Everend Utensils" / "models" / "realesrgan-ncnn-vulkan"

        cache_root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        return cache_root / "everend-utensils" / "models" / "realesrgan-ncnn-vulkan"

    @classmethod
    def binary_path(cls) -> Path:
        name = "realesrgan-ncnn-vulkan.exe" if platform.system() == "Windows" else "realesrgan-ncnn-vulkan"
        return cls.runtime_path() / name

    @classmethod
    def models_path(cls) -> Path:
        return cls.runtime_path() / "models"

    @classmethod
    def _ensure_runtime(cls, progress_callback: Optional[ProgressCallback] = None) -> tuple[Path, Path]:
        binary = cls.binary_path()
        models = cls.models_path()
        if binary.exists() and models.exists():
            return binary, models

        system = platform.system()
        url = cls.RUNTIME_URLS.get(system)
        if not url:
            raise RuntimeError(
                f"El runtime portable de Real-ESRGAN no está disponible para {system}."
            )

        runtime_root = cls.runtime_path()
        runtime_root.parent.mkdir(parents=True, exist_ok=True)
        cls._report(progress_callback, 10)

        with tempfile.TemporaryDirectory(prefix="everend-realesrgan-") as temporary_directory:
            archive_path = Path(temporary_directory) / "realesrgan-runtime.zip"
            extracted_path = Path(temporary_directory) / "extracted"
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "Everend-Utensils/0.1"})
                with urllib.request.urlopen(request, timeout=120) as response, archive_path.open("wb") as target:
                    total = int(response.headers.get("Content-Length", "0"))
                    downloaded = 0
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        target.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            cls._report(progress_callback, 10 + min(25, int(downloaded * 25 / total)))

                extracted_path.mkdir(parents=True, exist_ok=True)
                cls._safe_extract(archive_path, extracted_path)
                source_root = cls._find_runtime_root(extracted_path)
                if source_root is None:
                    raise RuntimeError("El archivo descargado no contiene el ejecutable de Real-ESRGAN.")

                staging_path = runtime_root.with_name(runtime_root.name + ".staging")
                if staging_path.exists():
                    shutil.rmtree(staging_path)
                shutil.copytree(source_root, staging_path)
                if runtime_root.exists():
                    shutil.rmtree(runtime_root)
                staging_path.replace(runtime_root)
                if system != "Windows":
                    current_mode = binary.stat().st_mode
                    binary.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            except RuntimeError:
                raise
            except Exception as exc:
                raise RuntimeError(
                    "No se pudo descargar el runtime de Real-ESRGAN. Comprueba la conexión "
                    "a Internet o instala el runtime portable manualmente."
                ) from exc

        if not binary.exists() or not models.exists():
            raise RuntimeError("El runtime de Real-ESRGAN se descargó sin sus modelos requeridos.")
        return binary, models

    @staticmethod
    def _safe_extract(archive_path: Path, destination: Path) -> None:
        destination_root = destination.resolve()
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.infolist():
                member_path = (destination / member.filename).resolve()
                if destination_root not in member_path.parents and member_path != destination_root:
                    raise RuntimeError("El archivo del runtime contiene una ruta de extracción no válida.")
                archive.extract(member, destination)

    @classmethod
    def _find_runtime_root(cls, extracted_path: Path) -> Optional[Path]:
        binary_name = cls.binary_path().name
        binary = next(extracted_path.rglob(binary_name), None)
        if binary is None:
            return None

        root = binary.parent
        models = root / "models"
        if not models.exists():
            candidate = next(extracted_path.rglob("models"), None)
            if candidate is not None:
                models = candidate
        if not models.exists():
            return None
        return root

    @staticmethod
    def _report(callback: Optional[ProgressCallback], value: int) -> None:
        if callback:
            callback(max(0, min(100, int(value))))
