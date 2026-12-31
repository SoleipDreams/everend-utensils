"""Lotes de varios archivos: aislamiento de errores, nombres únicos y opciones."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from PIL import Image

from src.core.job_queue import JobStore, recover_abandoned_jobs
from src.core.models import CancellationToken, OperationRequest
from src.core.operation_service import OperationService
from src.processors.pdf_processor import PDFProcessor
from src.utils.file_manager import OutputManager
from src.utils.file_selection import expand_paths


def make_pdf(path: Path, pages: int = 1, colors=(), text: str = "Hola") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    document = fitz.open()
    for number in range(pages):
        page = document.new_page()
        page.insert_text((72, 72), f"{text} {number + 1}")
        for index, (color, size) in enumerate(colors):
            picture = path.parent / f"_{color}_{size}.png"
            Image.new("RGB", (size, size), color).save(picture)
            page.insert_image(fitz.Rect(72, 100 + 60 * index, 122, 150 + 60 * index), filename=str(picture))
            picture.unlink()
    document.save(str(path))
    document.close()
    return path


class BatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "out"

    def run_operation(self, operation, files, params=None, **callbacks):
        service = OperationService(OutputManager(self.output))
        return service.run(OperationRequest(operation, files, params or {}, self.output), **callbacks)

    def test_extracts_images_from_several_pdfs_with_the_same_name(self):
        files = [
            make_pdf(self.root / "a" / "informe.pdf", 2, [("red", 40)]),
            make_pdf(self.root / "b" / "informe.pdf", 1, [("blue", 40), ("green", 40)]),
        ]
        result = self.run_operation("extract_images", files)

        self.assertEqual([len(item["output_files"]) for item in result.metadata["items"]], [1, 2])
        self.assertEqual(len(set(result.output_files)), 3)
        self.assertEqual({path.parent.name for path in result.output_files}, {"informe_imagenes", "informe_imagenes_2"})

    def test_extract_images_options(self):
        files = [make_pdf(self.root / f"{name}.pdf", 2, [("red", 40), ("blue", 8)]) for name in ("uno", "dos")]
        together = self.run_operation("extract_images", files, {"group_by_file": False, "min_size": 20})
        self.assertEqual(len(together.output_files), 2)
        self.assertEqual(len({path.parent for path in together.output_files}), 1)

        repeated = PDFProcessor.extract_images(files[0], self.root / "todas", skip_duplicates=False)
        self.assertEqual(len(repeated), 4)

    def test_one_broken_file_does_not_stop_the_others(self):
        broken = self.root / "roto.pdf"
        broken.write_bytes(b"esto no es un pdf")
        events, progress = [], []
        result = self.run_operation(
            "extract_text", [make_pdf(self.root / "a.pdf"), broken, make_pdf(self.root / "z.pdf")],
            item_callback=events.append, progress_callback=progress.append,
        )
        self.assertEqual([item["status"] for item in result.metadata["items"]], ["completed", "failed", "completed"])
        self.assertEqual(result.metadata["failed_count"], 1)
        self.assertEqual(len(result.output_files), 2)
        self.assertEqual([(event["index"], event["status"]) for event in events],
                         [(0, "running"), (0, "completed"), (1, "running"), (1, "failed"), (2, "running"), (2, "completed")])
        self.assertEqual(progress, sorted(progress))

        with self.assertRaisesRegex(RuntimeError, "roto.pdf"):
            self.run_operation("extract_text", [broken, broken])

    def test_rerun_never_overwrites(self):
        source = make_pdf(self.root / "a.pdf", 3)
        first = self.run_operation("split_pdf", [source])
        second = self.run_operation("split_pdf", [source], {"pages_per_file": 2})
        self.assertEqual(len(first.output_files), 3)
        self.assertEqual(len(second.output_files), 2)
        self.assertFalse(set(first.output_files) & set(second.output_files))

    def test_cancellation_stops_the_batch(self):
        token = CancellationToken()
        files = [make_pdf(self.root / f"{index}.pdf") for index in range(3)]
        with self.assertRaisesRegex(RuntimeError, "cancelada"):
            self.run_operation("extract_text", files, cancellation_token=token,
                               item_callback=lambda event: event["status"] == "completed" and token.cancel())
        self.assertEqual(len(list((self.output / "Texts").iterdir())), 1)

    def test_page_ranges(self):
        self.assertEqual(PDFProcessor.parse_page_ranges("1-3, 5,8-", 9), [[0, 1, 2], [4], [7, 8]])
        self.assertEqual(PDFProcessor.parse_page_ranges("-2", 9), [[0, 1]])
        for invalid in ("0", "3-1", "10", "a", "-", ""):
            with self.assertRaises(ValueError, msg=invalid):
                PDFProcessor.parse_page_ranges(invalid, 9)
        result = self.run_operation("split_pdf", [make_pdf(self.root / "a.pdf", 5)], {"page_ranges": "2-3,5"})
        self.assertEqual([fitz.open(path).page_count for path in result.output_files], [2, 1])

    def test_watermark_follows_the_visible_orientation(self):
        source = self.root / "a.pdf"
        document = fitz.open()
        for rotation in (0, 90, 180, 270):
            document.new_page().set_rotation(rotation)
        document.save(str(source))
        document.close()
        result = self.run_operation("add_watermark", [source], {"watermark_text": "BORRADOR"})
        with fitz.open(str(result.output_files[0])) as marked:
            for page in marked:
                line = page.get_text("dict")["blocks"][0]["lines"][0]
                direction = fitz.Point(line["dir"]) * fitz.Matrix(page.rotation_matrix.a, page.rotation_matrix.b, page.rotation_matrix.c, page.rotation_matrix.d, 0, 0)
                self.assertGreater(direction.x, 0.5, page.rotation)
                self.assertLess(direction.y, -0.5, page.rotation)

    def test_compression_reduces_images_and_never_grows(self):
        picture = self.root / "foto.png"
        Image.effect_noise((1600, 1600), 80).convert("RGB").save(picture)
        source = self.root / "foto.pdf"
        document = fitz.open()
        document.new_page().insert_image(fitz.Rect(50, 50, 350, 350), filename=str(picture))
        document.save(str(source))
        document.close()
        sizes = {level: self.run_operation("compress_pdf", [source], {"compression": level}).output_files[0].stat().st_size for level in ("light", "balanced", "strong")}
        self.assertLess(sizes["strong"], sizes["balanced"])
        self.assertLess(sizes["balanced"], source.stat().st_size / 2)
        self.assertLessEqual(sizes["light"], source.stat().st_size)
        with self.assertRaises(ValueError):
            self.run_operation("compress_pdf", [source], {"compression": "maxima"})

    def test_protected_pdf_explains_the_problem(self):
        source = self.root / "clave.pdf"
        document = fitz.open()
        document.new_page()
        document.save(str(source), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
        for operation in ("extract_text", "extract_images", "compress_pdf", "pdf_to_images"):
            with self.assertRaisesRegex(Exception, "protegido con contraseña", msg=operation):
                self.run_operation(operation, [source])

    def test_expand_paths(self):
        make_pdf(self.root / "docs" / "b.pdf")
        make_pdf(self.root / "docs" / "sub" / "a.PDF")
        (self.root / "docs" / "nota.txt").write_text("x")
        (self.root / "docs" / "~$b.pdf").write_text("x")
        everything = expand_paths([self.root / "docs", self.root / "docs" / "b.pdf"], {".pdf"})
        self.assertEqual({path.name for path in everything["files"]}, {"b.pdf", "a.PDF"})
        self.assertEqual(everything["skipped"], 2)
        self.assertEqual(len(expand_paths([self.root / "docs"], {".pdf"}, recursive=False)["files"]), 1)
        self.assertTrue(expand_paths([self.root / "docs"], {".pdf"}, limit=1)["truncated"])
        with self.assertRaises(FileNotFoundError):
            expand_paths([self.root / "nada"])



class OwnedJobTests(unittest.TestCase):
    def test_a_job_that_needs_a_secret_only_runs_in_its_process(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            store = JobStore(Path(directory) / "jobs.sqlite3")
            dead = 2**22 + 12345
            job = store.enqueue("unlock_pdf", ["a.pdf"], {"password": "x"}, owner_pid=dead)
            self.assertEqual(job["parameters"], {})
            self.assertIsNone(store.claim_next(1))
            with patch("src.core.job_queue._process_exists", return_value=False):
                recover_abandoned_jobs(store)
            self.assertEqual(store.get_job(job["id"])["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
