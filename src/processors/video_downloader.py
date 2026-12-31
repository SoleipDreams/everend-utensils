"""Descarga de videos desde proveedores compatibles con yt-dlp."""

from __future__ import annotations

import importlib.util
import ipaddress
import shutil
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

from .audio_processor import AudioProcessor
from .video_converter import AUDIO_OUTPUT_CODECS


ProgressCallback = Callable[[int], None]
StatusCallback = Callable[[str], None]
CancellationChecker = Callable[[], bool]


class VideoDownloader:
    """Descarga un único video de cualquier extractor compatible con yt-dlp."""

    _QUALITIES = {"best", "2160", "1440", "1080", "720", "480", "360"}
    VIDEO_FORMATS = ("mp4", "webm")
    _PACKAGE_SPEC = "yt-dlp>=2024.12.13"
    _install_lock = Lock()

    @staticmethod
    def split_urls(value: str) -> list[str]:
        """Separa enlaces pegados con espacios o saltos de línea y conserva su orden."""
        return list(dict.fromkeys(value.split()))

    @staticmethod
    def validate_url(value: str) -> str:
        """Acepta URLs web y evita esquemas de archivos o destinos locales."""
        url = str(value or "").strip()
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in {"http", "https"} or not host:
            raise ValueError("La URL debe ser una dirección http:// o https:// válida.")
        if not parsed.path.strip("/") and not parsed.query:
            raise ValueError("La URL no parece apuntar a un video.")
        if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
            raise ValueError("No se admiten destinos locales.")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address and (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved):
            raise ValueError("No se admiten direcciones IP privadas o locales.")
        return url

    @staticmethod
    def dependency_status() -> Dict[str, Any]:
        """Devuelve el estado de yt-dlp y si puede instalarse en este entorno."""
        installed = importlib.util.find_spec("yt_dlp") is not None
        installable = not getattr(sys, "frozen", False) and importlib.util.find_spec("pip") is not None
        return {
            "ok": installed,
            "installable": installable,
            "dependencies": [
                {
                    "id": "yt-dlp",
                    "installed": installed,
                    "details": "Descarga de videos desde proveedores compatibles",
                }
            ],
            "message": "Descargador listo." if installed else "yt-dlp se instalará automáticamente al iniciar una descarga.",
        }

    @classmethod
    def install_dependencies(cls, status_callback: Optional[StatusCallback] = None) -> Dict[str, Any]:
        """Instala yt-dlp en el mismo Python que ejecuta el motor."""
        status = cls.dependency_status()
        if status["ok"]:
            return status
        if not status["installable"]:
            raise RuntimeError(
                "El ejecutable no contiene yt-dlp. Incluye la dependencia al construir el instalador con `.[all]`."
            )
        if status_callback:
            status_callback("Instalando yt-dlp automáticamente. Esto puede tardar unos segundos…")

        completed = subprocess.run(
            [sys.executable, "-m", "pip", "install", cls._PACKAGE_SPEC],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            check=False,
        )
        if completed.returncode != 0:
            details = (completed.stderr or completed.stdout).strip().splitlines()
            detail = details[-1] if details else "pip no devolvió detalles."
            raise RuntimeError(f"No se pudo instalar yt-dlp automáticamente: {detail}")

        final_status = cls.dependency_status()
        if not final_status["ok"]:
            raise RuntimeError("La instalación terminó, pero yt-dlp aún no está disponible.")
        if status_callback:
            status_callback("yt-dlp está listo. Inicializando la descarga…")
        return final_status

    @classmethod
    def _format_selector(cls, quality: str, container: str, ffmpeg_available: bool) -> str:
        if container in AUDIO_OUTPUT_CODECS:
            if not ffmpeg_available:
                raise RuntimeError("Se requiere FFmpeg para descargar solo el audio.")
            # Some direct video links do not declare their audio codec.
            return "bestaudio/best[acodec!=?none]"
        if quality not in cls._QUALITIES:
            raise ValueError("La calidad debe ser best, 2160, 1440, 1080, 720, 480 o 360.")
        if container not in cls.VIDEO_FORMATS:
            raise ValueError(f"Formato de descarga no compatible: {container}")

        height = "" if quality == "best" else f"[height<={quality}]"
        if not ffmpeg_available:
            # La versión ligera no incluye FFmpeg. No restringimos el stream
            # progresivo a una extensión concreta porque algunos proveedores
            # solo publican el mejor formato combinado como WebM.
            return f"best{height}[ext={container}]/best{height}/best"
        audio_extension = "m4a" if container == "mp4" else "webm"
        preferred = f"bestvideo{height}[ext={container}]+bestaudio[ext={audio_extension}]"
        generic = f"bestvideo{height}+bestaudio"
        progressive = f"best{height}[ext={container}]/best{height}"
        return f"{preferred}/{generic}/{progressive}/best"

    @staticmethod
    def _ffmpeg_path() -> Optional[Path]:
        bundled = AudioProcessor._bundled_ffmpeg()
        if bundled:
            return bundled
        located = shutil.which("ffmpeg")
        return Path(located) if located else None

    @staticmethod
    def _format_size(value: Any) -> str:
        try:
            size = float(value or 0)
        except (TypeError, ValueError):
            return "?"
        units = ("B", "KiB", "MiB", "GiB")
        unit = units[0]
        for unit in units:
            if abs(size) < 1024 or unit == units[-1]:
                return f"{size:.1f} {unit}" if unit != "B" else f"{size:.0f} B"
            size /= 1024
        return "?"

    @staticmethod
    def _format_duration(value: Any) -> str:
        try:
            seconds = max(0, int(float(value)))
        except (TypeError, ValueError):
            return "--:--"
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"

    @staticmethod
    def _resolve_output_path(
        downloader: Any,
        info: Dict[str, Any],
        output_folder: Path,
        container: str,
        before: Dict[Path, int],
    ) -> Path:
        candidates: list[Path] = []
        for key in ("filepath", "_filename"):
            value = info.get(key)
            if value:
                candidates.append(Path(str(value)))
        for requested in info.get("requested_downloads") or []:
            value = requested.get("filepath") or requested.get("_filename")
            if value:
                candidates.append(Path(str(value)))
        try:
            prepared = Path(downloader.prepare_filename(info))
            candidates.extend([prepared, prepared.with_suffix(f".{container}")])
        except Exception:
            pass

        if container in AUDIO_OUTPUT_CODECS:
            for path in candidates:
                if (
                    path.suffix.lower() == f".{container}"
                    and path.parent.resolve() == output_folder.resolve()
                    and path.is_file()
                ):
                    return path
            raise RuntimeError("yt-dlp terminó, pero no se encontró el archivo de audio.")

        existing = [path for path in candidates if path.is_file()]
        if existing:
            return max(existing, key=lambda path: path.stat().st_mtime_ns)

        changed = [
            path
            for path in output_folder.iterdir()
            if path.is_file()
            and path.suffix.lower() in {".mp4", ".webm", ".mkv"}
            and (path not in before or path.stat().st_mtime_ns > before[path])
        ]
        if changed:
            return max(changed, key=lambda path: path.stat().st_mtime_ns)
        raise RuntimeError("yt-dlp terminó, pero no se encontró el video descargado.")

    @staticmethod
    def publish_download(source: Path, output_folder: Path) -> Path:
        """Publica una descarga completa sin reemplazar un archivo existente."""
        destination = output_folder / source.name
        index = 2
        while True:
            try:
                destination.touch(exist_ok=False)
                break
            except FileExistsError:
                destination = output_folder / f"{source.stem}_{index}{source.suffix}"
                index += 1
        try:
            return source.replace(destination)
        except OSError:
            destination.unlink(missing_ok=True)
            raise

    def download_video(
        self,
        url: str,
        output_folder: Path,
        quality: str = "best",
        container: str = "mp4",
        progress_callback: Optional[ProgressCallback] = None,
        status_callback: Optional[StatusCallback] = None,
        cancellation_checker: Optional[CancellationChecker] = None,
    ) -> Dict[str, Any]:
        """Descarga un video individual y devuelve su ruta y metadatos."""
        normalized_url = self.validate_url(url)
        notify = status_callback or (lambda _message: None)
        audio_only = container in AUDIO_OUTPUT_CODECS
        ffmpeg = self._ffmpeg_path()
        format_selector = self._format_selector(quality, container, ffmpeg is not None)
        notify("Inicializando el descargador de videos…")
        status = self.dependency_status()
        if not status["ok"]:
            with self._install_lock:
                self.install_dependencies(status_callback=notify)

        import yt_dlp

        output_folder = Path(output_folder)
        output_folder.mkdir(parents=True, exist_ok=True)
        if not ffmpeg:
            notify("FFmpeg no está disponible; se intentará un stream progresivo del proveedor…")
        before = {} if audio_only else {
            path: path.stat().st_mtime_ns for path in output_folder.iterdir() if path.is_file()
        }
        notify("Consultando información del proveedor…")
        last_reported = -1
        last_console_at = 0.0
        active_filename = ""

        class YTDLPLogger:
            """Redirige advertencias y errores de yt-dlp a la consola de la UI."""

            def debug(self, message: str) -> None:
                # yt-dlp usa debug para su barra de progreso; esa información
                # llega de forma estructurada mediante progress_hooks.
                if message and not message.startswith("[debug]"):
                    notify(f"yt-dlp | {message}")

            def warning(self, message: str) -> None:
                if message:
                    notify(f"yt-dlp | ADVERTENCIA: {message}")

            def error(self, message: str) -> None:
                if message:
                    notify(f"yt-dlp | ERROR: {message}")

        def check_cancelled() -> None:
            if cancellation_checker and cancellation_checker():
                raise RuntimeError("La operación fue cancelada por el usuario.")

        def report(download: Dict[str, Any]) -> None:
            nonlocal last_reported, last_console_at, active_filename
            check_cancelled()
            filename = Path(str(download.get("filename") or "video")).name
            if download.get("status") == "finished":
                if progress_callback:
                    progress_callback(95)
                notify(f"yt-dlp | Pista completada: {filename}")
                notify("Descarga de las pistas completada. Preparando el archivo…")
                return
            total = download.get("total_bytes") or download.get("total_bytes_estimate")
            current = download.get("downloaded_bytes", 0)
            if total:
                download_percent = min(100, max(0, int(float(current) / float(total) * 100)))
                percent = 10 + min(85, int(download_percent * 0.85))
                if progress_callback:
                    progress_callback(percent)
                now = time.monotonic()
                if filename != active_filename:
                    active_filename = filename
                    notify(f"yt-dlp | Descargando: {filename}")
                    last_console_at = now
                if percent // 5 > last_reported // 5:
                    last_reported = percent
                    notify(f"Descargando {'audio' if audio_only else 'video'}… {download_percent}%")
                if now - last_console_at >= 0.5:
                    speed = self._format_size(download.get("speed")) + "/s" if download.get("speed") else "--"
                    eta = self._format_duration(download.get("eta")) if download.get("eta") is not None else "--:--"
                    notify(
                        f"yt-dlp | {download_percent:02d}% | {self._format_size(current)} / "
                        f"{self._format_size(total)} | {speed} | ETA {eta}"
                    )
                    last_console_at = now

        options: Dict[str, Any] = {
            "format": format_selector,
            "noplaylist": True,
            "restrictfilenames": True,
            "quiet": True,
            "no_warnings": False,
            "logger": YTDLPLogger(),
            "progress_hooks": [report],
        }
        if ffmpeg:
            options["ffmpeg_location"] = str(ffmpeg)
        if audio_only:
            options["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": container}]
        else:
            options["merge_output_format"] = container

        try:
            workspace = TemporaryDirectory(dir=output_folder) if audio_only else nullcontext(output_folder)
            with workspace as directory:
                download_folder = Path(directory)
                options["outtmpl"] = str(download_folder / "%(title)s [%(id)s].%(ext)s")
                with yt_dlp.YoutubeDL(options) as downloader:
                    info = downloader.extract_info(normalized_url, download=True)
                    if not isinstance(info, dict):
                        raise RuntimeError("yt-dlp no devolvió información válida del video.")
                    output_path = self._resolve_output_path(downloader, info, download_folder, container, before)
                if audio_only:
                    check_cancelled()
                    output_path = self.publish_download(output_path, output_folder)
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001 - se presenta un error accionable en la interfaz
            message = str(exc)
            if not ffmpeg and "Requested format is not available" in message:
                raise RuntimeError(
                    "Este video no ofrece un stream progresivo compatible. "
                    "Descarga el complemento FFmpeg para la versión ligera o usa la versión completa."
                ) from exc
            raise RuntimeError(f"No se pudo descargar {'el audio' if audio_only else 'el video'}: {message}") from exc

        notify("Audio descargado correctamente." if audio_only else "Video descargado correctamente.")
        return {
            "output_path": output_path,
            "title": info.get("title", output_path.stem),
            "video_id": info.get("id", ""),
            "uploader": info.get("uploader", ""),
            "provider": info.get("extractor_key") or info.get("extractor", ""),
            "duration": info.get("duration"),
            "quality": "best" if audio_only else quality,
            "format": container,
            "url": normalized_url,
        }
