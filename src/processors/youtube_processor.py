"""Compatibilidad histórica para el descargador de videos."""

from . import video_downloader as _video_downloader

# Se expone también este módulo para que integraciones antiguas que parcheaban
# ``youtube_processor.subprocess`` sigan funcionando durante la transición.
subprocess = _video_downloader.subprocess


# Se conserva el nombre público para no romper integraciones existentes.
YouTubeProcessor = _video_downloader.VideoDownloader

__all__ = ["YouTubeProcessor"]
