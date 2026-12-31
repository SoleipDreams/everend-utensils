"""Escanear con el celular: esquinas, limpieza, orden, privacidad y fallos, con fotos inventadas."""

import asyncio
import base64
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import fitz
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scan_samples import CASES, corner_error, draw_page, take_photo, without_document
from src.agent_cli import main as cli
from src.core.job_queue import JobStore
from src.core.models import CancellationToken, OperationRequest
from src.core.operation_service import OperationService
from src.mcp.server import _job_summary, _validate_arguments, create_server, operation_tool
from src.processors import photo_scan
from src.processors.ocr_engine import OcrUnavailable, OcrWord
from src.processors.photo_scan_clean import clean_colour, read_paper
from src.processors.photo_scan_detect import FULL_PHOTO, find_sheet
from src.utils.file_manager import OutputManager


class FakeSession:
    """Lee solo si la franja roja del título queda arriba, como un motor que no entiende el texto girado."""

    max_dimension = 10000
    opened = 0

    def __init__(self, _language="auto"):
        type(self).opened += 1

    def recognize(self, path):
        image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR).astype(int)
        red = (image[:, :, 2] - image[:, :, 1] > 70) & (image[:, :, 2] - image[:, :, 0] > 70)
        rows, columns = np.nonzero(red)
        if not len(rows) or rows.mean() > image.shape[0] * 0.3 or np.ptp(columns) < np.ptp(rows):
            return [OcrWord("xq1", 5, 5, 20, 20, 1)]
        return [OcrWord(word, 60 + index * 130, 100, 110, 24, 1) for index, word in enumerate(("Reunión", "biblioteca", "inventario", "escuela"))]

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def no_ocr(_language="auto"):
    raise OcrUnavailable("No hay ningún idioma instalado.")


class ScanCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.service = OperationService(OutputManager(str(self.folder / "salida")))

    def save(self, name, image, **options):
        path = self.folder / name
        Image.fromarray(image[:, :, ::-1]).save(path, **options)
        return path

    def photo(self, name="foto.jpg", kind="a4", **options):
        page, text = draw_page(kind, 1)
        made = take_photo(page, text, **options)
        return self.save(name, made.image), made

    def scan(self, files, session=no_ocr, **params):
        with patch.object(photo_scan.OcrSession, "__new__", side_effect=AssertionError("no se debe abrir el OCR real")):
            original = photo_scan.scan_to_pdf
            with patch("src.core.operation_service.scan_to_pdf", lambda *args, **kwargs: original(*args, **kwargs, session_factory=session)):
                return self.service.run(OperationRequest("scan_photos", files, params, self.folder / "salida"))

    def plan(self, files, session=no_ocr, **params):
        return photo_scan.plan_scan(files, params, lambda _value: None, CancellationToken(), session)


class CornerTests(ScanCase):
    def test_normal_photos_stay_under_one_percent(self):
        errors = []
        for index, (name, kind, options) in enumerate(CASES[:-1]):
            with self.subTest(name):
                page, text = draw_page(kind, 1)
                made = take_photo(page, text, **options, seed=index)
                sheet = find_sheet(made.image)
                self.assertTrue(sheet.found)
                errors.append(corner_error(sheet.corners, made))
                self.assertLess(errors[-1], 0.03)
        self.assertLess(float(np.mean(errors)), 0.01)

    def test_photos_without_visible_edges_are_not_cropped(self):
        for kind in ("wood", "marble", "landscape", "objects", "page", "page with box", "page with picture"):
            with self.subTest(kind):
                sheet = find_sheet(without_document(kind, 2))
                self.assertFalse(sheet.found)
                self.assertEqual(sheet.corners, FULL_PHOTO)

    def test_a_sheet_that_leaves_the_photo_keeps_its_heading(self):
        _, made = self.photo(tilt=(32, -14), fill=0.85)
        sheet = find_sheet(made.image)
        if sheet.found:
            self.assertLess(min(y for _, y in sheet.corners), 0.03)


class CleaningTests(unittest.TestCase):
    def test_shadow_goes_and_printed_colour_stays(self):
        page, _ = draw_page("a4", 1)
        shaded = page.astype(np.float32)
        shaded[:, page.shape[1] // 2:] *= 0.55
        shaded = cv2.GaussianBlur(shaded, (0, 0), 3).astype(np.uint8)
        clean = clean_colour(shaded, read_paper(shaded))
        height, width = page.shape[:2]
        self.assertGreater(clean[int(height * 0.95), int(width * 0.75)].min(), 245)
        self.assertGreater(clean[int(height * 0.95), int(width * 0.25)].min(), 245)
        blue, green, red = (int(value) for value in clean[int(height * 0.862), int(width * 0.13)])
        self.assertGreater(green - red, 40)

    def test_a_grey_box_inside_the_sheet_is_not_a_shadow(self):
        page, _ = draw_page("a4", 1)
        page[900:1200, 400:1200] = 120
        clean = clean_colour(page, read_paper(page))
        self.assertLess(int(clean[1050, 800].max()), 160)


class ScanTests(ScanCase):
    def test_one_pdf_with_the_size_of_each_sheet(self):
        first, _ = self.photo("uno.jpg")
        second, _ = self.photo("dos.jpg", "letter", background="cloth")
        original = first.read_bytes()
        result = self.scan([first, second])
        self.assertEqual(len(result.output_files), 1)
        with fitz.open(result.output_files[0]) as document:
            sizes = [tuple(round(value) for value in page.rect[2:]) for page in document]
        self.assertEqual(sizes, [(595, 842), (612, 792)])
        self.assertLess(result.output_files[0].stat().st_size, 2 * 330 * 1024)
        self.assertEqual(first.read_bytes(), original)
        self.assertIn("sin texto", " ".join(result.metadata["warnings"]))

    def test_corrections_order_and_exclusion(self):
        files = [self.photo(f"{name}.jpg", seed=index)[0] for index, name in enumerate(("a", "b", "c"))]
        box = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.5], [0.1, 0.5]]
        result = self.scan(files, order=["c.jpg", str(files[0])], photos=[{"file": "b.jpg", "exclude": True}, {"file": "c.jpg", "corners": box, "rotation": 90, "mode": "bw"}], one_per_photo=True)
        names = [path.name for path in result.output_files]
        self.assertEqual(len(names), 2)
        self.assertIn("_c_", names[0])
        item = result.metadata["items"][0]
        self.assertEqual((item["mode"], item["rotation"], item["cropped"]), ("bw", 90, True))
        with fitz.open(result.output_files[0]) as document:
            image = document[0].get_images()[0]
            self.assertEqual(image[4], 1)
            self.assertLess(image[2], image[3])

    def test_a_correction_for_an_unknown_photo_is_reported(self):
        path, _ = self.photo()
        result = self.scan([path], photos=[{"file": "otra.jpg", "rotation": 90}])
        self.assertIn("otra.jpg", " ".join(result.metadata["warnings"]))

    def test_invalid_corrections_are_refused(self):
        path, _ = self.photo()
        for corners in ([[0, 0], [1, 1], [1, 0], [0, 1]], [[0, 0], [1, 0], [1, 2], [0, 1]], [[0, 0], [1, 0]], "esquinas"):
            with self.subTest(corners), self.assertRaises(ValueError):
                self.scan([path], photos=[{"file": path.name, "corners": corners}])

    def test_a_damaged_photo_does_not_stop_the_others(self):
        good, _ = self.photo("buena.jpg")
        bad = self.folder / "rota.jpg"
        bad.write_bytes(b"nada")
        iphone = self.folder / "iphone.heic"
        iphone.write_bytes(b"\0\0\0\x18ftypheic")
        result = self.scan([bad, good, iphone])
        self.assertEqual(result.metadata["failed_count"], 2)
        self.assertEqual([item["status"] for item in result.metadata["items"]], ["failed", "completed", "failed"])
        if ".heic" not in Image.registered_extensions():
            self.assertIn("El más compatible", result.metadata["items"][2]["error"])
        with self.assertRaises(RuntimeError):
            self.scan([bad])

    def test_two_sides_of_a_card_share_a_page(self):
        front, _ = self.photo("frente.jpg", "card", size=(1600, 1200), fill=0.6)
        back, _ = self.photo("dorso.jpg", "card", size=(1600, 1200), fill=0.6, seed=4)
        extra, _ = self.photo("suelta.jpg", "card", size=(1600, 1200), fill=0.6, seed=5)
        result = self.scan([front, back, extra], two_sided=True)
        with fitz.open(result.output_files[0]) as document:
            self.assertEqual([len(page.get_images()) for page in document], [2, 1])
            boxes = sorted((page_box for page_box in (document[0].get_image_bbox(image) for image in document[0].get_images(full=True))), key=lambda box: box.y0)
        self.assertAlmostEqual(boxes[0].width / 72 * 25.4, 85.6, delta=0.5)
        self.assertLess(boxes[0].y1, boxes[1].y0)
        self.assertIn("suelta.jpg", " ".join(result.metadata["warnings"]))

    def test_upside_down_and_sideways_sheets_are_turned_only_with_proof(self):
        flipped, _ = self.photo("reves.jpg", roll=183)
        sideways, _ = self.photo("lado.jpg", roll=92)
        plan = self.plan([flipped, sideways], FakeSession)
        for entry in plan["photos"]:
            image = cv2.imdecode(np.frombuffer(base64.b64decode(entry["after"].split(",")[1]), np.uint8), cv2.IMREAD_COLOR).astype(int)
            rows = np.nonzero(image[:, :, 2] - image[:, :, 1] > 70)[0]
            self.assertGreater(image.shape[0], image.shape[1])
            self.assertLess(rows.mean(), image.shape[0] * 0.3)
        self.assertTrue(all(entry["rotation"] == 0 for entry in self.plan([flipped, sideways])["photos"]))

    def test_recognized_text_can_be_searched(self):
        path, _ = self.photo()
        result = self.scan([path], FakeSession)
        with fitz.open(result.output_files[0]) as document:
            self.assertTrue(document[0].search_for("biblioteca"))
        self.assertGreater(result.metadata["words"], 0)

    def test_text_recognition_that_stops_does_not_lose_the_pdf(self):
        class Broken(FakeSession):
            def recognize(self, path):
                raise RuntimeError("El reconocimiento se detuvo.")

        path, _ = self.photo()
        result = self.scan([path], Broken)
        self.assertTrue(result.output_files[0].exists())
        self.assertIn("se detuvo", " ".join(result.metadata["warnings"]))

    def test_cancelling_between_photos_leaves_nothing_behind(self):
        files = [self.photo(f"{index}.jpg", size=(600, 800))[0] for index in range(3)]
        token = CancellationToken()
        with self.assertRaises(RuntimeError):
            photo_scan.scan_to_pdf(files, {"recognize_text": False}, lambda name: self.folder / f"{name}.pdf", lambda _value: token.cancel(), token)
        self.assertEqual(list(self.folder.glob("*.pdf")), [])


class InputTests(ScanCase):
    def test_exif_orientation_is_respected(self):
        _, made = self.photo(size=(900, 1200))
        for orientation, method in ((3, Image.Transpose.ROTATE_180), (6, Image.Transpose.ROTATE_90), (8, Image.Transpose.ROTATE_270)):
            stored = np.asarray(Image.fromarray(made.image).transpose(method))
            exif = Image.Exif()
            exif[0x0112] = orientation
            image, _, _ = photo_scan.load_photo(self.save(f"{orientation}.png", stored, exif=exif))
            np.testing.assert_array_equal(image, made.image)

    def test_phone_metadata_does_not_reach_the_pdf(self):
        _, made = self.photo()
        exif = Image.Exif()
        exif[0x010F], exif[0x0110], exif[0x0131] = "FabricanteInventado", "ModeloSecreto77", "ProgramaDelTelefono"
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2], gps[29] = "S", (12.0, 34.0, 56.789), "2031:02:03"
        details = exif.get_ifd(0x8769)
        details[0x9003], details[0xA431] = "2031:02:03 04:05:06", "SERIE-998877"
        path = self.save("con_datos.jpg", made.image, exif=exif, comment=b"ComentarioPrivado")
        raw = path.read_bytes()
        secrets = [b"FabricanteInventado", b"ModeloSecreto77", b"ProgramaDelTelefono", b"SERIE-998877", b"2031:02:03", b"ComentarioPrivado"]
        self.assertTrue(all(secret in raw for secret in secrets))
        for mode in ("auto", "bw", "photo"):
            output = self.scan([path], FakeSession, scan_mode=mode).output_files[0]
            with fitz.open(output) as document:
                contents = output.read_bytes() + b"".join(document.xref_stream(xref) or b"" for xref in range(1, document.xref_length()) if document.xref_is_stream(xref))
                contents += b"".join(document.extract_image(image[0])["image"] for page in document for image in page.get_images())
                self.assertFalse(any(document.metadata.get(key) for key in ("title", "author", "subject", "keywords", "creator")))
            for secret in [*secrets, b"Exif\0", b"con_datos"]:
                self.assertNotIn(secret, contents)

    def test_unusual_files_are_read(self):
        page = draw_page("card", 1)[0]
        height, width = page.shape[:2]
        clear = np.dstack([page[:, :, ::-1], np.zeros((height, width), np.uint8)])
        Image.fromarray(clear).save(self.folder / "clara.png")
        self.assertGreater(photo_scan.load_photo(self.folder / "clara.png")[0].min(), 250)
        Image.fromarray((page[:, :, 0].astype(np.uint16) * 257)).save(self.folder / "gris16.png")
        self.assertLess(abs(photo_scan.load_photo(self.folder / "gris16.png")[0][:, :, 0].astype(int) - page[:, :, 0]).max(), 2)
        frames = [Image.fromarray(page), Image.fromarray(page)]
        frames[0].save(self.folder / "varias.tiff", save_all=True, append_images=frames[1:])
        self.assertIn("2 imágenes", photo_scan.load_photo(self.folder / "varias.tiff")[2][0])

    def test_huge_photos_are_reduced_or_refused(self):
        huge = self.folder / "grande.jpg"
        Image.new("L", (9000, 7000), 200).save(huge)
        self.assertLessEqual(max(photo_scan.load_photo(huge)[0].shape), 5000)
        with patch.object(photo_scan, "_MAX_PIXELS", 1000), self.assertRaisesRegex(ValueError, "demasiado grande"):
            photo_scan.load_photo(self.save("plana.png", np.zeros((90, 90, 3), np.uint8)))
        with patch.object(Image, "open", side_effect=Image.DecompressionBombError):
            self.assertEqual(photo_scan.load_photo(huge)[0].shape[:2], (1750, 2250))


class ProposalTests(ScanCase):
    def test_the_proposal_shows_what_is_doubtful(self):
        good, made = self.photo("hoja.jpg")
        filled = self.save("llena.jpg", without_document("page", 1))
        view = self.save("paisaje.jpg", without_document("landscape", 1))
        bad = self.folder / "rota.png"
        bad.write_bytes(b"nada")
        sheet, whole, scenery, broken = self.plan([good, filled, view, bad])["photos"]
        self.assertLess(corner_error(sheet["corners"], made), 0.01)
        self.assertEqual((sheet["mode"], sheet["sheet"], sheet["needs_review"]), ("color", "a4", False))
        self.assertEqual((whole["found"], whole["mode"], whole["needs_review"]), (False, "color", True))
        self.assertEqual((scenery["mode"], scenery["needs_review"]), ("photo", False))
        self.assertTrue(sheet["before"].startswith("data:image/jpeg;base64,") and sheet["after"])
        self.assertIn("error", broken)

    def test_the_stored_proposal_has_no_pictures_and_reaches_mcp(self):
        path, _ = self.photo()
        with patch("src.processors.photo_scan.OcrSession", no_ocr):
            result = self.service.run(OperationRequest("scan_photos", [path], {"preview_only": True, "recognize_text": False}, self.folder))
        self.assertEqual(result.output_files, [])
        self.assertNotIn("base64", json.dumps(result.metadata))
        job = {"id": "1", "operation_id": "scan_photos", "status": "completed", "progress": 100, "output_files": [], "metadata": result.metadata}
        self.assertEqual(len(_job_summary(job)["plan"]["photos"]), 1)

    def test_the_command_line_can_ask_for_the_proposal_only(self):
        path, _ = self.photo()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = cli(["run", "scan_photos", str(path), "--set", "preview_only=true", "--set", "recognize_text=false", "--output", str(self.folder / "cli"), "--json"])
        answer = json.loads(output.getvalue())
        self.assertEqual((code, answer["output_files"], len(answer["metadata"]["plan"]["photos"])), (0, [], 1))
        self.assertEqual(list((self.folder / "cli").rglob("*.pdf")), [])

    def test_an_agent_can_ask_for_the_proposal_and_then_for_the_pdf(self):
        path, _ = self.photo()
        store = JobStore(self.folder / "jobs.db")
        store.add_approved_folder(path.parent)
        enqueue = store.enqueue
        store.enqueue = lambda *args: enqueue(*args[:5], self.folder / "mcp", True)
        server, manager = create_server(store)
        self.addCleanup(manager.shutdown)
        handler = server.get_request_handler("tools/call").handler

        def call(**arguments):
            arguments = {"input_files": [str(path)], "recognize_text": False, "wait_seconds": 30, **arguments}
            return json.loads(asyncio.run(handler(None, SimpleNamespace(name="run_scan_photos", arguments=arguments))).content[0].text)

        proposal = call(preview_only=True)
        self.assertEqual(proposal["status"], "completed", proposal)
        self.assertEqual(len(proposal["plan"]["photos"]), 1)
        self.assertEqual(list((self.folder / "mcp").rglob("*.pdf")), [])
        self.assertEqual(call()["status"], "completed")
        self.assertEqual(len(list((self.folder / "mcp").rglob("*.pdf"))), 1)

    def test_the_engine_starts_without_numpy_and_opencv(self):
        code = (
            "import sys; sys.modules['numpy'] = None; sys.modules['cv2'] = None\n"
            "from pathlib import Path\nimport src.core.operation_service\nfrom src.core.plans import plan_operation\n"
            "try: plan_operation('scan_photos', [Path(sys.argv[1])], {})\n"
            "except RuntimeError as error: print('plain:', error)\n"
        )
        path, _ = self.photo()
        done = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(path)], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8")
        self.assertIn("plain:", done.stdout, done.stderr)

    def test_agents_can_send_only_the_files(self):
        schema = operation_tool("scan_photos")["input_schema"]
        self.assertEqual(schema["required"], [])
        _validate_arguments(schema, {"input_files": ["a.jpg"]})
        _validate_arguments(schema, {"input_files": ["a.jpg"], "photos": [{"file": "a.jpg", "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}], "order": ["a.jpg"]})


if __name__ == "__main__":
    unittest.main()
