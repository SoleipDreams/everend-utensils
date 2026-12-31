"""Pruebas unitarias del descargador de videos compatible con yt-dlp."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from src.processors.youtube_processor import YouTubeProcessor


class YouTubeProcessorTests(unittest.TestCase):
    def test_validate_url_accepts_supported_provider_urls(self):
        accepted = (
            "https://www.youtube.com/watch?v=abc123",
            "https://youtu.be/abc123",
            "https://www.youtube.com/shorts/abc123",
            "https://music.youtube.com/watch?v=abc123",
            "https://vimeo.com/123456",
        )

        for url in accepted:
            with self.subTest(url=url):
                self.assertEqual(YouTubeProcessor.validate_url(url), url)

    def test_validate_url_rejects_invalid_or_local_destinations(self):
        for url in ("file:///tmp/video.mp4", "https://www.youtube.com/", "http://localhost/video", "http://127.0.0.1/video", ""):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    YouTubeProcessor.validate_url(url)

    def test_format_selector_falls_back_to_progressive_stream_without_ffmpeg(self):
        selector = YouTubeProcessor._format_selector("720", "mp4", ffmpeg_available=False)

        self.assertEqual(selector, "best[height<=720][ext=mp4]/best[height<=720]/best")

    def test_format_selector_uses_generic_audio_video_fallback_with_ffmpeg(self):
        selector = YouTubeProcessor._format_selector("1080", "mp4", ffmpeg_available=True)

        self.assertEqual(
            selector,
            "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
            "bestvideo[height<=1080]+bestaudio/"
            "best[height<=1080][ext=mp4]/best[height<=1080]/best",
        )

    def test_audio_selector_accepts_direct_video_links_with_unknown_codec(self):
        self.assertEqual(
            YouTubeProcessor._format_selector("720", "mp3", ffmpeg_available=True),
            "bestaudio/best[acodec!=?none]",
        )

    def test_audio_result_uses_postprocessed_file_and_keeps_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output_folder = Path(directory)
            existing = output_folder / "Example [abc123].mp3"
            existing.write_bytes(b"first download")

            class FakeYoutubeDL:
                def __init__(self, options):
                    self.options = options

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def extract_info(self, _url, download=True):
                    source = Path(self.options["outtmpl"]).parent / "Example [abc123].webm"
                    source.write_bytes(b"source")
                    audio = source.with_suffix(".mp3")
                    audio.write_bytes(b"new audio")
                    return {"requested_downloads": [{"filepath": str(audio), "_filename": str(source)}]}

            fake_module = types.SimpleNamespace(YoutubeDL=FakeYoutubeDL)
            with patch.object(YouTubeProcessor, "dependency_status", return_value={"ok": True}), patch.object(
                YouTubeProcessor, "_ffmpeg_path", return_value=Path("ffmpeg")
            ), patch.dict(sys.modules, {"yt_dlp": fake_module}):
                result = YouTubeProcessor().download_video("https://youtu.be/abc123", output_folder, container="mp3")

            output = output_folder / "Example [abc123]_2.mp3"
            self.assertEqual(result["output_path"], output)
            self.assertEqual(existing.read_bytes(), b"first download")
            self.assertEqual(output.read_bytes(), b"new audio")
            self.assertCountEqual(output_folder.iterdir(), [existing, output])

    def test_dependency_status_is_serializable(self):
        status = YouTubeProcessor.dependency_status()

        self.assertIn("ok", status)
        self.assertIn("installable", status)
        self.assertEqual(status["dependencies"][0]["id"], "yt-dlp")

    def test_install_dependencies_uses_the_running_python(self):
        completed = types.SimpleNamespace(returncode=0, stderr="", stdout="")
        with patch.object(
            YouTubeProcessor,
            "dependency_status",
            side_effect=[{"ok": False, "installable": True}, {"ok": True, "installable": True}],
        ), patch("src.processors.youtube_processor.subprocess.run", return_value=completed) as run:
            result = YouTubeProcessor.install_dependencies()

        self.assertTrue(result["ok"])
        command = run.call_args.args[0]
        self.assertEqual(command[:3], [sys.executable, "-m", "pip"])
        self.assertIn("yt-dlp>=2024.12.13", command)

    def test_download_uses_embedded_api_and_returns_output_metadata(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-youtube-download-") as directory:
            output_folder = Path(directory)
            output_path = output_folder / "Example [abc123].mp4"
            messages = []

            class FakeYoutubeDL:
                def __init__(self, options):
                    self.options = options

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def extract_info(self, _url, download=True):
                    self.assert_download_requested = download
                    output_path.write_bytes(b"video")
                    for hook in self.options["progress_hooks"]:
                        hook({
                            "status": "downloading",
                            "filename": str(output_path),
                            "downloaded_bytes": 512,
                            "total_bytes": 1024,
                            "speed": 512,
                            "eta": 1,
                        })
                        hook({"status": "finished"})
                    return {"title": "Example", "id": "abc123", "uploader": "Tester"}

                def prepare_filename(self, _info):
                    return str(output_path)

            fake_module = types.SimpleNamespace(YoutubeDL=FakeYoutubeDL)
            with patch.object(YouTubeProcessor, "dependency_status", return_value={"ok": True}), patch.dict(
                sys.modules, {"yt_dlp": fake_module}
            ):
                result = YouTubeProcessor().download_video(
                    "https://youtu.be/abc123",
                    output_folder,
                    quality="720",
                    container="mp4",
                    status_callback=messages.append,
                )

            self.assertEqual(result["output_path"], output_path)
            self.assertEqual(result["video_id"], "abc123")
            self.assertIn("Consultando información del proveedor…", messages)
            self.assertTrue(any(line.startswith("yt-dlp |") for line in messages))
            self.assertIn("Video descargado correctamente.", messages)


if __name__ == "__main__":
    unittest.main()
