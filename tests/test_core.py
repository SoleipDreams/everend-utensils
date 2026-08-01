"""Pruebas rápidas del núcleo de operaciones."""

import tempfile
import unittest
from pathlib import Path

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
