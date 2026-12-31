"""The preview of a page has to be the page that the export writes."""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import fitz
from PIL import Image, ImageChops

from src.bridge.preview import PreviewQueue
from src.processors.pdf_editor_processor import PDFEditorProcessor
from src.processors.pdf_preview import PagePreviewer


def _shown(preview: dict) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(preview["data"]))).convert("RGB")


def _drawn(page: fitz.Page, scale: float) -> Image.Image:
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source, self.output = self.root / "source.pdf", self.root / "edited.pdf"
        picture = io.BytesIO()
        Image.linear_gradient("L").resize((60, 40)).convert("RGB").save(picture, "PNG")
        with fitz.open() as document:
            for number in range(3):
                page = document.new_page(width=300, height=400)
                page.insert_text((40, 60), f"Importe {number + 1}00", fontsize=14)
                page.insert_text((40, 90), "Texto intacto", fontsize=11)
                page.insert_image(fitz.Rect(40, 120, 140, 180), stream=picture.getvalue())
                page.add_highlight_annot(fitz.Rect(40, 80, 90, 94))
            document.save(self.source)
        self.inspection = PDFEditorProcessor().inspect(self.source)
        self.previewer = PagePreviewer()
        self.addCleanup(self.previewer.close)

    def _text_edit(self, page_index: int, old: str, new: str) -> dict:
        block = next(item for item in self.inspection["pages"][page_index]["text_blocks"] if old in item["text"])
        text = block["text"].replace(old, new)
        return {
            "id": "text", "page_id": f"source-{page_index}", "type": "edit_text", "z_index": 1, "style": {}, "bounds": {**block["bounds"], "width": 200},
            "payload": {"text": text, "original_text": block["text"], "runs": [{**block, "text": text}], "original_runs": [block], "original_bounds": [block["bounds"]]},
        }

    def _manifest(self, objects: list[dict], page_index: int | None = None, **extra) -> dict:
        pages = [{"id": f"source-{index}", "kind": "source", "source_index": index} for index in range(3) if page_index in (None, index)]
        return {"schema_version": 1, "source": {"fingerprint": self.inspection["fingerprint"]}, "pages": pages, "objects": objects, **extra}

    def assertSamePicture(self, left: Image.Image, right: Image.Image):
        self.assertEqual(left.size, right.size)
        self.assertLessEqual(max(high for _, high in ImageChops.difference(left, right).getextrema()), 2)

    def test_picture_is_the_exported_page(self):
        image = self.inspection["pages"][1]["image_blocks"][0]
        objects = [
            self._text_edit(1, "Importe", "Total"),
            {"id": "picture", "page_id": "source-1", "type": "edit_image", "z_index": 2, "rotation": 0,
             "bounds": {**image["bounds"], "x": 100}, "payload": {"action": "move", "image_id": image["id"], "original_bounds": image["bounds"], "flip_x": True}},
            {"id": "box", "page_id": "source-1", "type": "text", "z_index": 3, "bounds": {"x": 40, "y": 220, "width": 80, "height": 12},
             "payload": {"text": "Un texto nuevo que baja varias líneas"}, "style": {"font_size": 12}},
            {"id": "hidden", "page_id": "source-1", "type": "redaction", "z_index": 4, "bounds": {"x": 40, "y": 82, "width": 30, "height": 10}},
        ]
        manifest = self._manifest(objects, document_operations={"watermark": "BORRADOR", "page_numbers": True})
        for variant in ({}, {"rotation": 90}, {"crop": {"x": 20, "y": 30, "width": 250, "height": 300}}):
            with self.subTest(variant=variant):
                manifest["pages"][1] = {**manifest["pages"][1], **variant}
                PDFEditorProcessor().export(self.source, self.output, manifest)
                preview = self.previewer.render(self.source, "source-1", manifest, 2)
                with fitz.open(self.output) as document:
                    self.assertSamePicture(_shown(preview), _drawn(document[1], 2))
                self.assertEqual((preview["width"], preview["height"]), _shown(preview).size)
        # A manifest with only this page gives the same picture, with its real number.
        only = {**manifest, "pages": [manifest["pages"][1]]}
        self.assertEqual(self.previewer.render(self.source, "source-1", only, 2)["data"], preview["data"])

    def test_areas_are_those_of_the_result(self):
        image = self.inspection["pages"][0]["image_blocks"][0]
        longer = self._text_edit(0, "Importe", "Importe total acumulado")
        objects = [
            longer,
            {"id": "picture", "page_id": "source-0", "type": "edit_image", "bounds": image["bounds"], "rotation": 90, "payload": {"action": "move", "image_id": image["id"], "original_bounds": image["bounds"]}},
            {"id": "box", "page_id": "source-0", "type": "text", "bounds": {"x": 40, "y": 220, "width": 80, "height": 12}, "payload": {"text": "Un texto nuevo que baja varias líneas"}, "style": {"font_size": 12}},
        ]
        preview = self.previewer.render(self.source, "source-0", self._manifest(objects, 0), 1)
        placed = {item["id"]: item for item in preview["objects"]}
        self.assertAlmostEqual(placed["text"]["bounds"]["width"], fitz.get_text_length("Importe total acumulado 100", fontsize=14), delta=0.5)
        self.assertAlmostEqual(placed["text"]["bounds"]["y"], longer["payload"]["original_bounds"][0]["y"], delta=0.1)
        self.assertEqual(placed["text"]["font_size"], 14)
        self.assertAlmostEqual(placed["picture"]["bounds"]["width"], image["bounds"]["height"], delta=0.1)
        self.assertIsNone(placed["picture"]["font_size"])
        self.assertGreater(placed["box"]["bounds"]["height"], 30)

    def test_warnings_and_errors_name_the_page_of_the_document(self):
        manifest = self._manifest([self._text_edit(2, "Importe", "Жан")], 2)
        details = self.previewer.render(self.source, "source-2", manifest)["warning_details"]
        self.assertEqual((details[0]["page"], details[0]["object_id"], details[0]["code"]), (3, "text", "letters_substituted"))
        lost = self._text_edit(2, "Importe", "Total")
        lost["payload"]["original_bounds"] = [{"x": 200, "y": 300, "width": 30, "height": 10}]
        with self.assertRaisesRegex(ValueError, "página 3"):
            self.previewer.render(self.source, "source-2", self._manifest([lost], 2))

    def test_repeated_previews_reuse_the_document_until_the_file_changes(self):
        manifest = self._manifest([self._text_edit(0, "Importe", "Total")], 0)
        first = self.previewer.render(self.source, "source-0", manifest)
        with mock.patch("src.processors.pdf_preview._open_pdf", side_effect=AssertionError("opened again")):
            self.assertEqual(self.previewer.render(self.source, "source-0", manifest)["data"], first["data"])
        with fitz.open() as document:
            document.new_page().insert_text((40, 60), "Otro")
            document.save(self.source)  # The file is not locked either.
        os.utime(self.source, (1, 1))
        with self.assertRaisesRegex(ValueError, "cambio"):
            self.previewer.render(self.source, "source-0", manifest)

    def test_protected_documents_need_their_password_every_time(self):
        protected = self.root / "protected.pdf"
        with fitz.open(self.source) as document:
            document.save(protected, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="owner")
        manifest = {"schema_version": 1, "export_options": {"encryption": {"user_password": ""}}}
        self.assertTrue(self.previewer.render(protected, "source-0", manifest, password="1234")["data"])
        with self.assertRaises(PermissionError):
            self.previewer.render(protected, "source-0", manifest)

    def test_scale_is_limited(self):
        manifest = self._manifest([], 0)
        self.assertEqual(self.previewer.render(self.source, "source-0", manifest, 0.01)["width"], 150)
        self.assertEqual(self.previewer.render(self.source, "source-0", manifest, 99)["width"], 1200)
        with fitz.open() as document:
            document.new_page(width=3000, height=3000)
            document.save(self.output)
        large = self.previewer.render(self.output, "source-0", {"schema_version": 1}, 4)
        self.assertLessEqual(large["width"] * large["height"], 16_100_000)


class PreviewQueueTests(unittest.TestCase):
    def test_only_the_newest_waiting_request_of_a_document_is_drawn(self):
        replies: queue.Queue = queue.Queue()
        previews = PreviewQueue(replies.put)
        self.addCleanup(previews.close)
        started, release = threading.Event(), threading.Event()

        def ask(payload):
            started.set()
            release.wait(10)
            return {"id": payload["id"], "ok": True}

        with mock.patch.object(previews, "_ask", ask):
            previews.submit({"id": "running", "input_file": "a.pdf"})
            self.assertTrue(started.wait(10))
            previews.submit({"id": "old", "input_file": "a.pdf"})
            previews.submit({"id": "other", "input_file": "b.pdf"})
            previews.submit({"id": "new", "input_file": "a.pdf"})
            reply = replies.get(timeout=10)
            self.assertEqual((reply["id"], reply["ok"], reply["code"]), ("old", False, "superseded"))
            release.set()
            self.assertEqual([replies.get(timeout=10)["id"] for _ in range(3)], ["running", "other", "new"])

    def test_bridge_answers_other_requests_and_survives_errors(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            source = Path(folder) / "informe ñ.pdf"
            with fitz.open() as document:
                document.new_page(width=200, height=200).insert_text((20, 40), "Hola")
                document.save(source)
            requests = [
                {"id": "missing", "command": "preview_pdf_page", "input_file": str(Path(folder) / "no.pdf"), "page_id": "source-0", "manifest": {"schema_version": 1}},
                {"id": "good", "command": "preview_pdf_page", "input_file": str(source), "page_id": "source-0", "manifest": {"schema_version": 1}, "scale": 1},
                {"id": "tools", "command": "list_tools"},
            ]
            bridge = subprocess.Popen(
                [sys.executable, "-m", "src.bridge.cli"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=Path(__file__).resolve().parents[1], env={**os.environ, "LOCALAPPDATA": folder}, encoding="utf-8",
            )
            watchdog = threading.Timer(90, bridge.kill)
            watchdog.start()
            try:
                for request in requests:
                    bridge.stdin.write(json.dumps(request) + "\n")
                bridge.stdin.flush()
                order, replies = [], {}
                while len(replies) < 3:
                    reply = json.loads(bridge.stdout.readline())
                    if reply.get("id") in {"missing", "good", "tools"}:
                        order.append(reply["id"])
                        replies[reply["id"]] = reply
                self.assertEqual(order[0], "tools")
                self.assertFalse(replies["missing"]["ok"])
                self.assertEqual((replies["good"]["type"], replies["good"]["preview"]["width"], replies["good"]["preview"]["mime"]), ("result", 200, "image/png"))
                begin = time.monotonic()
                bridge.stdin.close()
                bridge.wait(timeout=20)
                self.assertLess(time.monotonic() - begin, 15)
            finally:
                watchdog.cancel()
                bridge.kill()
                bridge.wait()
                bridge.stdout.close()


if __name__ == "__main__":
    unittest.main()
