"""Pruebas del contrato que consumirá la futura interfaz Tauri."""

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.bridge.cli import BridgeServer
from src.bridge.protocol import list_image_formats, list_tools, validate_files


class BridgeProtocolTests(unittest.TestCase):
    def test_requests_are_read_as_utf8_whatever_the_system_code_page(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            document = Path(folder) / "informe año 日本.pdf"
            document.write_bytes(b"%PDF-1.4")
            request = {"id": "utf8", "command": "validate_files", "operation_id": "extract_text", "input_files": [str(document)]}
            environment = {**os.environ, "LOCALAPPDATA": folder, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
            completed = subprocess.run(
                [sys.executable, "-m", "src.bridge.cli"],
                input=(json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"),
                capture_output=True,
                cwd=root,
                env=environment,
                timeout=60,
            )
        replies = [json.loads(line) for line in completed.stdout.decode("utf-8").splitlines()]
        result = next(reply for reply in replies if reply.get("id") == "utf8")
        self.assertTrue(result.get("valid"), result)

    def test_list_tools_exposes_complete_catalog(self):
        tools = list_tools()
        operation_ids = {tool["operation_id"] for tool in tools}
        self.assertEqual(len(tools), 24)
        self.assertIn("pdf_editor", operation_ids)
        editor = next(tool for tool in tools if tool["operation_id"] == "pdf_editor")
        self.assertEqual(editor["execution_mode"], "editor")
        self.assertIn("resize_image", operation_ids)
        self.assertIn("enhance_image", operation_ids)
        self.assertIn("audio_to_text", operation_ids)
        youtube = next(tool for tool in tools if tool["operation_id"] == "youtube_download")
        self.assertEqual(youtube["min_files"], 0)
        self.assertIn("url", youtube["parameters"])
        self.assertTrue(youtube["accepts_multiple_urls"])
        self.assertEqual(youtube["output_formats"], ["mp4", "webm", "mp3", "m4a", "wav", "flac"])
        converter = next(tool for tool in tools if tool["operation_id"] == "convert_video")
        self.assertEqual(converter["parameters"], ["container", "profile"])
        self.assertEqual(
            set(converter["output_formats"]),
            {"avi", "mkv", "mov", "mp4", "webm", "mp3", "m4a", "wav", "flac"},
        )

    def test_validate_files_accepts_supported_input_without_existence_check(self):
        result = validate_files("resize_image", [Path("image.png")], check_exists=False)
        self.assertTrue(result["valid"])
        self.assertEqual(result["operation"]["category"], "Imágenes")

    def test_image_formats_include_ico_from_pillow(self):
        formats = list_image_formats()
        names = {image_format["format"] for image_format in formats}
        self.assertIn("ICO", names)
        self.assertGreater(len(formats), 5)

    def test_validate_files_rejects_wrong_extension(self):
        result = validate_files("resize_image", [Path("document.pdf")], check_exists=False)
        self.assertFalse(result["valid"])

    def test_validate_files_rejects_missing_input(self):
        with tempfile.TemporaryDirectory() as directory:
            result = validate_files("resize_image", [Path(directory) / "missing.png"])
        self.assertFalse(result["valid"])
        self.assertIn("No se encontró", result["reason"])

    def test_preview_image_returns_original_dimensions_and_data_uri(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "sample.png"
            Image.new("RGB", (1800, 1200), "#127d98").save(image_path)
            output = io.StringIO()
            server = BridgeServer()
            server._protocol_stdout = output

            server.handle({"id": "image-preview", "command": "preview_image", "input_file": str(image_path)})

        result = json.loads(output.getvalue())
        self.assertEqual(result["type"], "result")
        self.assertTrue(result["ok"])
        self.assertEqual(result["preview"]["width"], 1800)
        self.assertEqual(result["preview"]["height"], 1200)
        self.assertTrue(result["preview"]["data_uri"].startswith("data:image/jpeg;base64,"))

    def test_preview_image_is_upright_when_the_photo_says_how_to_turn_it(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "phone.jpg"
            exif = Image.Exif()
            exif[0x0112] = 6
            Image.new("RGB", (400, 200), "#127d98").save(image_path, exif=exif)
            output = io.StringIO()
            server = BridgeServer()
            server._protocol_stdout = output

            server.handle({"id": "image-preview", "command": "preview_image", "input_file": str(image_path)})

        preview = json.loads(output.getvalue())["preview"]
        self.assertEqual((preview["width"], preview["height"]), (200, 400))
        with Image.open(io.BytesIO(base64.b64decode(preview["data_uri"].split(",", 1)[1]))) as shown:
            self.assertLess(shown.width, shown.height)

    def test_audio_dependency_response_keeps_the_request_id(self):
        output = io.StringIO()
        server = BridgeServer()
        server._protocol_stdout = output

        server.handle({"id": "audio-status", "command": "audio_dependencies"})

        result = json.loads(output.getvalue())
        self.assertEqual(result["id"], "audio-status")
        self.assertEqual(result["type"], "result")
        self.assertIn("ok", result)
        self.assertIn("dependencies", result)

    @patch("src.bridge.cli.AudioProcessor.install_dependencies")
    def test_audio_install_response_does_not_duplicate_ok(self, install_dependencies):
        install_dependencies.return_value = {
            "ok": True,
            "dependencies": [],
            "installable": True,
            "message": "Audio listo.",
        }
        output = io.StringIO()
        server = BridgeServer()
        server._protocol_stdout = output

        server.handle({"id": "audio-install", "command": "install_audio_dependencies"})

        result = json.loads(output.getvalue())
        self.assertEqual(result["id"], "audio-install")
        self.assertTrue(result["ok"])
        self.assertEqual(result["type"], "result")


if __name__ == "__main__":
    unittest.main()
