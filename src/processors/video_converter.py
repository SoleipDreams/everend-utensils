"""Conversión local de contenedores y códecs de video mediante FFmpeg."""

from __future__ import annotations

import importlib.util
import math
import queue
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from .audio_processor import AudioProcessor


VIDEO_INPUT_EXTENSIONS = frozenset({
    ".3g2", ".3gp", ".asf", ".avi", ".divx", ".dv", ".f4v", ".flv", ".h264", ".hevc",
    ".m2ts", ".m2v", ".m4v", ".mkv", ".mov", ".mp4", ".mpe", ".mpeg", ".mpg", ".mts",
    ".mxf", ".ogv", ".rm", ".rmvb", ".roq", ".ts", ".vob", ".webm", ".wmv",
})

AUDIO_OUTPUT_CODECS = {
    "mp3": ("libmp3lame", "-q:a", "2"),
    "m4a": ("aac", "-b:a", "192k"),
    "wav": ("pcm_s16le",),
    "flac": ("flac",),
}


class VideoConverter:
    """Transcodifica videos con perfiles compatibles o pensados para edición."""

    OUTPUT_CONTAINERS = frozenset({"mp4", "mov", "mkv", "webm", "avi"})

    @staticmethod
    def dependency_status() -> dict:
        """Indica si FFmpeg está disponible y si se puede instalar desde este entorno."""
        ffmpeg = AudioProcessor._bundled_ffmpeg()
        installable = importlib.util.find_spec("pip") is not None
        dependencies = [{
            "id": "ffmpeg",
            "installed": ffmpeg is not None,
            "details": str(ffmpeg) if ffmpeg else "",
            "installable": installable,
        }]
        return {
            "ok": ffmpeg is not None,
            "dependencies": dependencies,
            "installable": installable,
            "message": "FFmpeg está listo." if ffmpeg else "Falta FFmpeg para convertir videos.",
        }

    @staticmethod
    def install_dependencies() -> dict:
        """Instala el binario portátil de FFmpeg si el equipo aún no tiene uno."""
        status = VideoConverter.dependency_status()
        if status["ok"]:
            return status
        if not status["installable"]:
            raise RuntimeError("Este entorno no incluye pip. Instala FFmpeg o ejecuta pip install imageio-ffmpeg.")

        completed = subprocess.run(
            [sys.executable, "-m", "pip", "install", "imageio-ffmpeg>=0.5.1"],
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
            raise RuntimeError(f"No se pudo instalar FFmpeg: {detail}")

        final_status = VideoConverter.dependency_status()
        if not final_status["ok"]:
            raise RuntimeError("La instalación terminó, pero FFmpeg sigue sin estar disponible.")
        return final_status

    def convert_video(
        self,
        input_path: Path,
        output_path: Path,
        container: str = "mp4",
        profile: str = "compatible",
        progress_callback: Optional[Callable[[int], None]] = None,
        status_callback: Optional[Callable[[str], None]] = None,
        cancellation_checker: Optional[Callable[[], bool]] = None,
    ) -> Path:
        """Convierte el video y devuelve la ruta de salida."""
        input_path = Path(input_path)
        output_path = Path(output_path)
        container = str(container).strip().lower().lstrip(".")
        profile = str(profile).strip().lower()
        if container not in self.OUTPUT_CONTAINERS and container not in AUDIO_OUTPUT_CODECS:
            raise ValueError(f"Formato de salida no compatible: {container}")
        if profile not in {"compatible", "editing"}:
            raise ValueError(f"Perfil de video no compatible: {profile}")
        if profile == "editing" and container != "mov":
            raise ValueError("El perfil ProRes para edición requiere el contenedor MOV.")
        if not input_path.is_file():
            raise FileNotFoundError(f"No se encontró el video: {input_path}")
        if output_path.exists():
            raise FileExistsError(f"El archivo de salida ya existe: {output_path}")

        ffmpeg = AudioProcessor._bundled_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("No se encontró FFmpeg. Instala imageio-ffmpeg o añade FFmpeg al PATH.")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if status_callback:
            status_callback("Analizando la duración del video…")
        duration = self._probe_duration(ffmpeg, input_path)
        if status_callback:
            status_callback(
                "Extrayendo audio con FFmpeg…" if container in AUDIO_OUTPUT_CODECS
                else "Convirtiendo video con FFmpeg…"
            )

        command = self._build_command(ffmpeg, input_path, output_path, container, profile)
        updates: queue.Queue[Optional[str]] = queue.Queue()
        with tempfile.TemporaryFile() as error_output:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=error_output,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            reader = threading.Thread(target=self._read_progress, args=(process.stdout, updates), daemon=True)
            reader.start()
            last_progress = -1
            cancelled = False
            try:
                while process.poll() is None:
                    if cancellation_checker and cancellation_checker():
                        cancelled = True
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                        break
                    try:
                        line = updates.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    if line is None:
                        continue
                    key, separator, value = line.partition("=")
                    if separator and key in {"out_time_us", "out_time_ms", "out_time"} and duration:
                        seconds = self._parse_progress_time(key, value)
                        if seconds is not None:
                            progress = min(99, max(0, int(seconds * 100 / duration)))
                            if progress != last_progress and progress_callback:
                                progress_callback(progress)
                                last_progress = progress

                return_code = process.wait()
                reader.join(timeout=1)
                if cancelled or (cancellation_checker and cancellation_checker()):
                    self._remove_partial(output_path)
                    raise RuntimeError("La conversión fue cancelada por el usuario.")
                if return_code != 0:
                    error_output.seek(0)
                    details = error_output.read().decode("utf-8", errors="replace")
                    self._remove_partial(output_path)
                    if container in AUDIO_OUTPUT_CODECS and "matches no streams" in details:
                        raise RuntimeError("El video no contiene una pista de audio.")
                    lines = [line.strip() for line in details.splitlines() if line.strip()]
                    detail = " ".join(lines[-3:])
                    reason = f" FFmpeg: {detail}" if detail else ""
                    raise RuntimeError(f"FFmpeg no pudo convertir el video.{reason}")
            except BaseException:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                self._remove_partial(output_path)
                raise

        if progress_callback:
            progress_callback(100)
        return output_path

    @staticmethod
    def _build_command(ffmpeg: Path, source: Path, destination: Path, container: str, profile: str) -> list[str]:
        command = [
            str(ffmpeg), "-hide_banner", "-nostdin", "-loglevel", "error", "-n",
            "-i", str(source),
        ]
        audio_codec = AUDIO_OUTPUT_CODECS.get(container)
        if audio_codec is None:
            command.extend(["-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0",
                            "-map_chapters", "0", "-sn", "-dn"])
        if audio_codec:
            command.extend(["-map", "0:a:0", "-map_metadata", "0", "-vn", "-sn", "-dn", "-c:a", *audio_codec])
        elif profile == "editing":
            command.extend(["-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le", "-c:a", "pcm_s16le"])
        elif container == "webm":
            command.extend(["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-deadline", "good", "-cpu-used", "2", "-c:a", "libopus", "-b:a", "128k"])
        elif container == "avi":
            command.extend(["-c:v", "mpeg4", "-q:v", "5", "-c:a", "libmp3lame", "-q:a", "4"])
        else:
            command.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"])
            if container == "mp4":
                command.extend(["-movflags", "+faststart"])
        command.extend(["-progress", "pipe:1", "-nostats", str(destination)])
        return command

    @staticmethod
    def _probe_duration(ffmpeg: Path, input_path: Path) -> Optional[float]:
        try:
            result = subprocess.run(
                [str(ffmpeg), "-hide_banner", "-i", str(input_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        match = re.search(r"Duration:\s*(\d{2}):(\d{2}):(\d{2}(?:\.\d+)?)", result.stderr or "")
        if not match:
            return None
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    @staticmethod
    def _parse_progress_time(key: str, value: str) -> Optional[float]:
        if key in {"out_time_us", "out_time_ms"}:
            try:
                microseconds = float(value)
            except (ValueError, OverflowError):
                return None
            return max(0.0, microseconds / 1_000_000) if math.isfinite(microseconds) else None
        match = re.fullmatch(r"(\d+):(\d{2}):(\d{2}(?:\.\d+)?)", value.strip())
        if not match:
            return None
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    @staticmethod
    def _read_progress(stream, updates: queue.Queue[Optional[str]]) -> None:
        if stream is not None:
            for line in iter(stream.readline, ""):
                updates.put(line.strip())
            stream.close()
        updates.put(None)

    @staticmethod
    def _remove_partial(output_path: Path) -> None:
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            pass
