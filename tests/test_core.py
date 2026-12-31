"""Pruebas rápidas del núcleo de operaciones."""

import tempfile
import unittest
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

from reportlab.pdfgen import canvas
from PIL import Image

from src.core.models import OperationRequest
from src.core.operation_registry import OperationRegistry
from src.core.operation_service import OperationService
from src.utils.file_manager import OutputManager


class OperationCoreTests(unittest.TestCase):
    def test_registry_filters_by_extension_and_count(self):
        pdf = [Path("sample.pdf")]
        many_pdfs = [Path("one.pdf"), Path("two.pdf")]
        self.assertIn("pdf_to_images", {item.operation_id for item in OperationRegistry.compatible(pdf)})
        self.assertNotIn("merge_pdfs", {item.operation_id for item in OperationRegistry.compatible(pdf)})
        self.assertIn("merge_pdfs", {item.operation_id for item in OperationRegistry.compatible(many_pdfs)})

    def test_youtube_operation_accepts_url_without_input_files(self):
        definition = OperationRegistry.get("youtube_download")

        self.assertTrue(definition.supports([]))
        self.assertEqual(definition.parameters, ("url", "format", "quality"))

    def test_youtube_download_routes_url_and_metadata_to_processor(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-youtube-test-") as directory:
            root = Path(directory)
            output = root / "video.mp4"
            youtube_processor = Mock()
            youtube_processor.download_video.return_value = {
                "output_path": output,
                "title": "Example video",
                "video_id": "abc123",
                "quality": "720",
                "format": "mp4",
            }

            result = OperationService(
                OutputManager(root / "output"),
                youtube_processor=youtube_processor,
            ).run(
                OperationRequest(
                    "youtube_download",
                    [],
                    {"url": "https://youtu.be/abc123", "quality": "720", "format": "mp4"},
                    root / "output",
                )
            )

            self.assertEqual(result.output_files, [output])
            self.assertEqual(result.metadata["video_id"], "abc123")
            youtube_processor.download_video.assert_called_once()

    def test_download_batch_runs_concurrently_and_retains_successful_files(self):
        urls = [f"https://example.com/{name}" for name in ("first", "second", "broken")]
        started = Barrier(len(urls))
        progress = []

        def download(url, folder, **callbacks):
            started.wait(timeout=5)
            callbacks["progress_callback"](50)
            if url == urls[-1]:
                raise RuntimeError("Archivo no disponible")
            path = folder / "same-title.mp4"
            path.write_text(url, encoding="utf-8")
            return {"output_path": path}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            downloader = Mock()
            downloader.download_video.side_effect = download
            service = OperationService(OutputManager(root), youtube_processor=downloader)
            result = service.run(
                OperationRequest("youtube_download", [], {"url": "  ".join([*urls, "\n" + urls[0]])}),
                progress_callback=progress.append,
            )

            self.assertEqual(downloader.download_video.call_count, len(urls))
            self.assertEqual([path.read_text(encoding="utf-8") for path in result.output_files], urls[:2])
            self.assertCountEqual((root / "Videos").iterdir(), result.output_files)
            self.assertEqual(result.metadata["download_errors"], [{"url": urls[-1], "message": "Archivo no disponible"}])
            self.assertEqual(progress, sorted(progress))
            self.assertEqual(progress[-1], 100)

    def test_pdf_to_images_runs_without_poppler(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-test-") as directory:
            root = Path(directory)
            source = root / "sample.pdf"
            document = canvas.Canvas(str(source))
            document.drawString(72, 720, "Everend Utensils")
            document.save()

            manager = OutputManager(root / "output")
            result = OperationService(manager).run(
                OperationRequest("pdf_to_images", [source], {}, root / "output")
            )

            self.assertEqual(len(result.output_files), 1)
            self.assertTrue(result.output_files[0].exists())

    def test_image_converter_uses_pillow_formats_and_extensions(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-image-test-") as directory:
            root = Path(directory)
            source = root / "sample.png"
            Image.new("RGBA", (32, 24), (30, 120, 220, 255)).save(source)
            manager = OutputManager(root / "output")
            service = OperationService(manager)

            result = service.run(
                OperationRequest(
                    "convert_format",
                    [source],
                    {"format": "TIFF", "extension": ".tif"},
                    root / "output",
                )
            )

            self.assertEqual(result.output_files[0].suffix, ".tif")
            self.assertTrue(result.output_files[0].exists())
            with Image.open(result.output_files[0]) as converted:
                self.assertEqual(converted.format, "TIFF")

    def test_enhance_image_routes_scale_and_tile_to_ai_processor(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-ai-test-") as directory:
            root = Path(directory)
            source = root / "sample.jpg"
            Image.new("RGB", (32, 24), (30, 120, 220)).save(source)
            ai_processor = Mock()

            def fake_enhance(input_path, output_path, scale, tile_size, progress_callback, cancellation_checker):
                self.assertEqual(input_path, source)
                self.assertEqual(scale, 2)
                self.assertEqual(tile_size, 128)
                Image.new("RGB", (64, 48), (30, 120, 220)).save(output_path)
                if progress_callback:
                    progress_callback(100)
                return output_path

            ai_processor.enhance_image.side_effect = fake_enhance
            output = root / "output"
            result = OperationService(OutputManager(output), image_processor=ai_processor).run(
                OperationRequest("enhance_image", [source], {"scale": 2, "tile_size": 128}, output)
            )

            self.assertTrue(result.output_files[0].name.endswith("_sample_mejorada_x2.png"))
            self.assertTrue(result.output_files[0].exists())
            ai_processor.enhance_image.assert_called_once()

    def test_output_manager_can_keep_results_in_the_base_folder(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-output-test-") as directory:
            root = Path(directory) / "output"
            manager = OutputManager(root, create_subfolders=False)

            output_path = manager.get_output_path("pdf", "document.pdf")

            self.assertEqual(output_path.parent, root)
            self.assertEqual(manager.get_output_directory("image"), root)
            self.assertFalse((root / "PDFs").exists())

    def test_pdf_split_without_subfolders_writes_directly_to_output(self):
        with tempfile.TemporaryDirectory(prefix="everend-utensils-flat-output-test-") as directory:
            root = Path(directory)
            source = root / "sample.pdf"
            document = canvas.Canvas(str(source))
            document.drawString(72, 720, "First page")
            document.showPage()
            document.drawString(72, 720, "Second page")
            document.save()

            output = root / "output"
            result = OperationService(OutputManager(output, create_subfolders=False)).run(
                OperationRequest("split_pdf", [source], {}, output)
            )

            self.assertEqual(len(result.output_files), 2)
            self.assertTrue(all(path.parent == output for path in result.output_files))


if __name__ == "__main__":
    unittest.main()
