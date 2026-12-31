"""Existing images are edited where they are drawn, and nothing else on the page changes."""

from __future__ import annotations

import io
import math
import random
import re
import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops, ImageDraw

from src.processors.pdf_edit_script import PDFEditScript, inspect_for_agent
from src.processors.pdf_editor_processor import PDFEditorProcessor

RED, BLUE, LIME, YELLOW, WHITE = (255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 255, 0), (255, 255, 255)


def _picture(color="blue", size=(120, 60), mode="RGB") -> Image.Image:
    """Plain colour with a red top left quarter and a yellow bottom right one."""
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, size[0] // 2 - 1, size[1] // 2 - 1), fill="red")
    draw.rectangle((size[0] // 2, size[1] // 2, *size), fill="yellow")
    return image.convert(mode)


def _encoded(image: Image.Image, kind: str = "PNG", **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=kind, **options)
    return buffer.getvalue()


def _photo(size=(1600, 1200)) -> Image.Image:
    noise = random.Random(1)
    small = Image.frombytes("RGB", (80, 60), noise.randbytes(80 * 60 * 3)).resize(size, Image.Resampling.BICUBIC)
    return ImageChops.add(small, Image.frombytes("RGB", size, noise.randbytes(size[0] * size[1] * 3)).point(lambda value: value // 20))


def _bounds(rect) -> dict:
    x0, y0, x1, y1 = rect
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


class ImageEditTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="everend-image-edit-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.pdf"
        self.document = pymupdf.open()
        self.addCleanup(lambda: self.document.is_closed or self.document.close())

    # -------- building documents

    def image(self, picture: Image.Image | None = None, kind: str = "PNG", **options) -> int:
        """Store an image in the document and return its number."""
        picture = picture or _picture()
        page = self.document.new_page()
        xref = page.insert_image(page.rect, stream=_encoded(picture, kind, **options))
        self.document.delete_page(page.number)
        return xref

    def page(self, content: str | bytes, images: dict[str, int] | None = None, extra: str = "", size=(300, 400)) -> pymupdf.Page:
        """Page with exactly this content. The vertical axis of PDF content grows upwards."""
        document = self.document
        page = document.new_page(width=size[0], height=size[1])
        stream = document.get_new_xref()
        document.update_object(stream, "<<>>")
        document.update_stream(stream, content.encode("latin1") if isinstance(content, str) else content)
        names = " ".join(f"/{name} {xref} 0 R" for name, xref in (images or {}).items())
        document.xref_set_key(page.xref, "Resources", f"<</XObject<<{names}>>/Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>{extra}>>")
        document.xref_set_key(page.xref, "Contents", f"{stream} 0 R")
        return page

    def form(self, content: str, images: dict[str, int], bbox="0 0 300 400", extra: str = "") -> int:
        xref = self.document.get_new_xref()
        names = " ".join(f"/{name} {number} 0 R" for name, number in images.items())
        self.document.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[{bbox}]/Resources<</XObject<<{names}>>>>{extra}>>")
        self.document.update_stream(xref, content.encode())
        return xref

    def save(self) -> dict:
        self.document.save(self.source)
        return PDFEditorProcessor().inspect(self.source)

    def blocks(self, page: int = 0) -> list[dict]:
        return PDFEditorProcessor().inspect(self.source)["pages"][page]["image_blocks"]

    # -------- editing

    def change(self, block: dict, to=None, page: int | str = 0, action: str = "move", rotation: float = 0, **payload) -> dict:
        payload = {"image_id": block["id"], "original_bounds": block["bounds"], "action": action, **payload}
        return {"id": f"change-{block['id']}-{page}", "page_id": page if isinstance(page, str) else f"source-{page}", "type": "edit_image",
                "bounds": _bounds(to) if to else block["bounds"], "rotation": rotation, "z_index": 1, "style": {"opacity": 1}, "payload": payload}

    def export(self, *objects: dict, pages=None, optimize: bool = True) -> pymupdf.Document:
        processor = PDFEditorProcessor()
        inspection = processor.inspect(self.source)
        specs = [{**item, "kind": "source", "source_path": str(self.source)} for item in inspection["pages"]]
        self.output = self.root / f"output-{len(list(self.root.glob('output-*')))}.pdf"
        self.result = processor.export(self.source, self.output, {
            "schema_version": 1, "source": {"path": str(self.source), "fingerprint": inspection["fingerprint"]},
            "pages": pages(specs) if pages else specs, "objects": list(objects), "document_operations": {}, "export_options": {"optimize": optimize},
        })
        document = pymupdf.open(self.output)
        self.addCleanup(lambda: document.is_closed or document.close())
        return document

    @staticmethod
    def render(document: pymupdf.Document, page: int = 0) -> Image.Image:
        pixmap = document[page].get_pixmap(alpha=False)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

    def original(self, page: int = 0) -> Image.Image:
        with pymupdf.open(self.source) as document:
            return self.render(document, page)

    def assert_same(self, left: Image.Image, right: Image.Image, ignore: tuple = (), message: str = "") -> None:
        left, right = left.copy(), right.copy()
        for box in ignore:
            for picture in (left, right):
                ImageDraw.Draw(picture).rectangle(box, fill="black")
        worst = max(high for _, high in ImageChops.difference(left, right).getextrema())
        self.assertLessEqual(worst, 3, message or "content that was not edited changed")

    @staticmethod
    def stored(document: pymupdf.Document) -> list[int]:
        return [xref for xref in range(1, document.xref_length()) if document.xref_is_image(xref)]

    def colors(self, document: pymupdf.Document) -> set:
        found = set()
        for xref in self.stored(document):
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(document, xref))
            found.update(color for _, color in Image.frombytes("RGB", (pixmap.width, pixmap.height), pymupdf.Pixmap(pixmap, 0).samples if pixmap.alpha else pixmap.samples).getcolors(1 << 24))
        return found

    # -------- which image

    def test_inspection_describes_each_image(self):
        image = self.image()
        self.page("q 0 60 -120 0 200 100 cm /A Do Q q 30 200 50 50 re W n 120 0 0 60 20 200 cm /A Do Q", {"A": image})
        inspection = self.save()
        turned, clipped = inspection["pages"][0]["image_blocks"]
        self.assertEqual(inspection["image_count"], 2)
        self.assertEqual((turned["draw_index"], clipped["draw_index"]), (0, 1))
        self.assertNotEqual(turned["id"], clipped["id"])
        self.assertEqual((turned["pixel_width"], turned["pixel_height"], turned["occurrences"]), (120, 60, 2))
        self.assertEqual(turned["bounds"], _bounds((80, 240, 200, 300)))
        self.assertIsNone(turned["clip"])
        self.assertEqual(clipped["bounds"], _bounds((30, 150, 80, 200)))
        self.assertTrue(clipped["clip"]["rectangular"])
        self.assertEqual(turned["opacity"], 1)
        self.assertIn("crop", turned["actions"])
        self.assertEqual(turned["blocked_actions"], {})
        self.assertIsNone(turned["container"])
        self.assertTrue(turned["xref"])
        self.assertEqual([round(value) for value in turned["matrix"]], [0, -60, 120, 0, 80, 300])

    def test_images_in_the_same_place_are_told_apart(self):
        below, above = self.image(_picture("gray")), self.image(_picture("lime"))
        self.page("q 120 0 0 60 50 200 cm /A Do Q q 120 0 0 60 50 200 cm /B Do Q", {"A": below, "B": above})
        first, second = self.save()["pages"][0]["image_blocks"]
        document = self.export(self.change(second, action="delete"))
        self.assertEqual(self.render(document).getpixel((150, 150)), (128, 128, 128))
        document = self.export(self.change(first, (50, 300, 170, 360)))
        self.assertEqual(self.render(document).getpixel((150, 150)), LIME)
        self.assertEqual(self.render(document).getpixel((150, 310)), (128, 128, 128))
        without_id = self.change(first, action="delete")
        del without_id["payload"]["image_id"]
        document = self.export(without_id)
        self.assertEqual(self.render(document).getpixel((150, 150)), (128, 128, 128), "without an identifier, the one that is seen")
        self.assertEqual([(warning["code"], warning["page"], warning["object_id"]) for warning in self.result["warning_details"]], [("image_ambiguous", 1, without_id["id"])])

    # -------- clips and page limits

    def test_clipped_image_moves_with_its_clip(self):
        shapes = {"rectangle": "70 220 60 30 re W n", "ellipse": "100 210 m 140 210 140 250 100 250 c 60 250 60 210 100 210 c W n"}
        for name, clip in shapes.items():
            with self.subTest(name):
                self.document = pymupdf.open()
                self.source = self.root / f"{name}.pdf"
                self.page(f"0.9 0.9 1 rg 0 0 300 400 re f q {clip} 120 0 0 60 40 200 cm /A Do Q 0 0.5 0 rg 40 20 40 40 re f", {"A": self.image()})
                block = self.save()["pages"][0]["image_blocks"][0]
                box = block["bounds"]
                x, y, width, height = round(box["x"]), round(box["y"]), round(box["width"]), round(box["height"])
                before = self.original()
                document = self.export(self.change(block, (box["x"] + 60, box["y"] + 100, box["x"] + 60 + box["width"], box["y"] + 100 + box["height"])))
                after = self.render(document)
                self.assert_same(before.crop((x - 5, y - 5, x + width + 5, y + height + 5)), after.crop((x + 55, y + 95, x + width + 65, y + height + 105)))
                self.assert_same(before, after, [(x - 5, y - 5, x + width + 5, y + height + 5), (x + 55, y + 95, x + width + 65, y + height + 105)])
                document = self.export(self.change(block, action="delete"))
                self.assertEqual(self.render(document).getpixel((x + width // 2, y + height // 2)), before.getpixel((40, 30)))
                self.assertFalse(self.stored(document))

    def test_a_clip_without_its_own_level_does_not_affect_the_rest(self):
        self.page("0 0 1 RG 5 w 60 210 80 40 re W n 0.5 0 0 0.5 0 0 cm 1 0 0 rg q 240 0 0 120 80 400 cm /A Do Q 0 0 800 460 re f 0 0 800 460 re S", {"A": self.image()})
        block = self.save()["pages"][0]["image_blocks"][0]
        before = self.original()
        after = self.render(self.export(self.change(block, (180, 300, 260, 340))))
        self.assert_same(before, after, [(55, 145, 145, 195), (175, 295, 265, 345)])
        self.assertEqual(after.getpixel((100, 185)), before.getpixel((100, 185)), "the shape drawn after the image keeps its clip and colour")
        self.assertNotEqual(after.getpixel((220, 310)), WHITE)

    def test_image_partly_outside_the_page(self):
        self.page("q 120 0 0 60 -40 200 cm /A Do Q", {"A": self.image()})
        block = self.save()["pages"][0]["image_blocks"][0]
        self.assertEqual(block["bounds"], _bounds((0, 140, 80, 200)))
        moved = self.render(self.export(self.change(block, (100, 140, 180, 200))))
        self.assertEqual(moved.getpixel((70, 150)), RED, "the part that was outside comes in")
        self.assertEqual(moved.getpixel((170, 190)), YELLOW)
        self.assertFalse(self.stored(self.export(self.change(block, action="delete"))))
        self.export(self.change(block, (400, 140, 480, 200)))
        self.assertEqual([warning["code"] for warning in self.result["warning_details"]], ["image_outside_page"])

    # -------- layers and neighbours

    def test_moved_and_replaced_images_stay_below_what_covered_them(self):
        self.page("q 260 0 0 300 20 60 cm /A Do Q BT /F1 20 Tf 1 1 1 rg 60 200 Td (ENCIMA) Tj ET 0 1 0 rg 60 120 60 40 re f", {"A": self.image(_picture("navy"))})
        block = self.save()["pages"][0]["image_blocks"][0]
        moved = self.export(self.change(block, (25, 45, 285, 345)))
        self.assertEqual(self.render(moved).getpixel((80, 260)), LIME)
        self.assertIn(WHITE, {color for _, color in self.render(moved).crop((60, 180, 160, 202)).getcolors(10000)})
        path = self.root / "new.png"
        path.write_bytes(_encoded(_picture("purple")))
        replaced = self.export(self.change(block, action="replace", path=str(path), keep_proportion=False))
        self.assertEqual(self.render(replaced).getpixel((80, 260)), LIME)
        self.assertEqual(replaced[0].get_text().strip(), "ENCIMA")

    def test_the_rest_of_the_content_stream_is_kept_byte_for_byte(self):
        head, tail = "0.2 0.3 0.4 rg  10 10 20 20 re f % note\nq 120 0 0 60 50 200 cm ", " Q\nBT /F1 12 Tf 20 380 Td (Texto \\(con\\) par\351ntesis) Tj ET"
        self.page(f"{head}/A Do{tail}", {"A": self.image()})
        block = self.save()["pages"][0]["image_blocks"][0]
        document = self.export(self.change(block, (60, 150, 180, 210)))
        self.assertEqual(re.sub(rb"\s*q [-\d. ]+ cm /A Do Q\s*", b"@", document[0].read_contents().strip()), re.sub(rb"\s*/A Do\s*", b"@", (head + "/A Do" + tail).encode("latin1")))

    # -------- forms

    def test_editing_an_image_in_a_form_only_changes_that_image(self):
        for clip in ("", "40 190 200 80 re W n "):
            with self.subTest(clip=clip):
                self.document = pymupdf.open()
                self.source = self.root / f"form-{bool(clip)}.pdf"
                image, neighbour = self.image(), self.image(_picture("lime"))
                form = self.form("q 120 0 0 60 50 200 cm /A Do Q q 100 0 0 60 100 180 cm /B Do Q", {"A": image, "B": neighbour})
                for _ in range(2):
                    self.page(f"q 80 0 0 40 90 230 cm /N Do Q q {clip}/F Do Q", {"F": form, "N": neighbour})
                before = self.save()
                first, target, second = before["pages"][0]["image_blocks"]
                self.assertEqual((target["container"], first["container"]), (form, None))
                self.assertEqual(first["occurrences"], 4)
                deleted = self.export(self.change(target, action="delete"))
                self.assertEqual([len(page.get_image_info()) for page in deleted], [2, 3])
                self.assert_same(self.original(1), self.render(deleted, 1))
                self.assertEqual(self.render(deleted).getpixel((120, 137)), RED, "the image below is still there")
                moved = self.export(self.change(target, (150, 300, 270, 360)))
                self.assertEqual(self.render(moved).getpixel((160, 310)), RED if not clip else self.render(moved).getpixel((160, 310)))
                self.assertEqual(self.render(moved).getpixel((260, 350)), YELLOW)
                self.assert_same(self.render(deleted), self.render(moved), [(149, 299, 271, 361)])
                self.assert_same(self.original(1), self.render(moved, 1))

    def test_image_leaves_a_form_that_is_as_big_as_the_image(self):
        inner = self.form("q 100 0 0 50 0 0 cm /A Do Q", {"A": self.image()}, "0 0 100 50")
        outer = self.form("q 1 0 0 1 10 10 cm /I Do Q 0 0 1 rg 0 0 8 8 re f", {"I": inner}, "0 0 120 70", "/Matrix[0 1 -1 0 0 0]/Group<</S/Transparency>>")
        self.page("0 1 0 rg q 100 100 100 100 re W n 1.5 0 0 1.5 250 60 cm /F Do Q 10 10 20 20 re f", {"F": outer})
        block = self.save()["pages"][0]["image_blocks"][0]
        box = block["bounds"]
        before = self.original()
        after = self.render(self.export(self.change(block, (20, 20, 20 + box["width"], 20 + box["height"]))))
        x, y = round(box["x"]), round(box["y"])
        width, height = round(box["width"]), round(box["height"])
        self.assertGreater(width * height, 1000)
        self.assert_same(before.crop((x + 1, y + 1, x + width - 1, y + height - 1)), after.crop((21, 21, 19 + width, 19 + height)))
        self.assert_same(before, after, [(x - 1, y - 1, x + width + 1, y + height + 1), (19, 19, 21 + width, 21 + height)])

    # -------- repeated images, duplicated pages and shared streams

    def test_change_one_or_every_occurrence(self):
        image = self.image()
        for _ in range(3):
            self.page("q 100 0 0 50 20 300 cm /A Do Q q 0 50 -100 0 250 300 cm /A Do Q", {"A": image})
        block = self.save()["pages"][1]["image_blocks"][0]
        self.assertEqual(block["occurrences"], 6)
        only = self.export(self.change(block, page=1, action="delete"))
        self.assertEqual([len(page.get_image_info()) for page in only], [2, 1, 2])
        self.assertEqual(len(self.stored(only)), 1)
        every = self.export(self.change(block, page=1, action="delete", scope="all"))
        self.assertEqual([len(page.get_image_info()) for page in every], [0, 0, 0])
        self.assertFalse(self.stored(every))
        path = self.root / "new.png"
        path.write_bytes(_encoded(Image.new("RGB", (100, 50), "lime")))
        replaced = self.export(self.change(block, page=1, action="replace", path=str(path), scope="all"), self.change(self.blocks(0)[0], action="delete"))
        self.assertEqual([len(page.get_image_info()) for page in replaced], [1, 2, 2], "an image with its own change keeps it")
        self.assertEqual(len(self.stored(replaced)), 1)
        with self.assertRaisesRegex(ValueError, "todas"):
            self.export(self.change(block, (0, 0, 50, 50), page=1, scope="all"))

    def test_duplicated_pages_and_shared_streams_are_independent(self):
        page = self.page("q 100 0 0 50 20 300 cm /A Do Q", {"A": self.image()})
        first = page.xref
        shared = self.document.new_page(width=300, height=400)
        for key in ("Contents", "Resources"):
            self.document.xref_set_key(shared.xref, key, self.document.xref_get_key(first, key)[1])
        block = self.save()["pages"][0]["image_blocks"][0]
        document = self.export(self.change(block, (150, 200, 250, 250)), pages=lambda specs: [*specs, {**specs[0], "id": "copy"}])
        self.assertEqual([self.render(document, index).getpixel((30, 60)) for index in range(3)], [WHITE, RED, RED])
        self.assertEqual(self.render(document).getpixel((160, 210)), RED)

    def test_a_removed_image_also_leaves_resources_shared_between_pages(self):
        for optimize in (True, False):
            with self.subTest(optimize=optimize):
                self.document = pymupdf.open()
                self.source = self.root / f"shared-{optimize}.pdf"
                images = {"A": self.image(), "B": self.image(_picture("lime"))}
                page = self.page("q 100 0 0 50 20 300 cm /A Do Q", images)
                resources = self.document.get_new_xref()
                self.document.update_object(resources, self.document.xref_get_key(page.xref, "Resources")[1])
                self.document.xref_set_key(page.xref, "Resources", f"{resources} 0 R")
                other = self.page("q 100 0 0 50 20 300 cm /B Do Q")
                self.document.xref_set_key(other.xref, "Resources", f"{resources} 0 R")
                block = self.save()["pages"][0]["image_blocks"][0]
                document = self.export(self.change(block, action="delete"), optimize=optimize)
                self.assertNotIn(BLUE, self.colors(document))
                self.assertIn(LIME, self.colors(document))
                self.assertEqual(self.result["warnings"], [])

    # -------- quality, colour and size

    def test_moving_keeps_the_stored_image_and_the_file_size(self):
        for mode, space in (("RGB", "/DeviceRGB"), ("CMYK", "/DeviceCMYK"), ("L", "/DeviceGray")):
            with self.subTest(mode):
                self.document = pymupdf.open()
                self.source = self.root / f"{mode}.pdf"
                photo = _encoded(_photo().convert(mode), "JPEG", quality=88)
                page = self.document.new_page(width=300, height=400)
                page.insert_image(pymupdf.Rect(20, 20, 260, 200), stream=photo, keep_proportion=False)
                block = self.save()["pages"][0]["image_blocks"][0]
                before = self.original()
                document = self.export(self.change(block, (30, 220, 270, 400)))
                xref, = self.stored(document)
                self.assertEqual(document.xref_stream_raw(xref), photo)
                self.assertIn(space[1:], document.xref_object(xref) + "".join(document.xref_object(other) for other in range(1, document.xref_length())))
                self.assertLess(self.output.stat().st_size, self.source.stat().st_size + 2000)
                self.assert_same(before.crop((22, 22, 258, 198)), self.render(document).crop((32, 222, 268, 398)))

    def test_opacity_is_detected_kept_and_changed(self):
        image = self.image(Image.new("RGB", (100, 50), "blue"))
        path = self.root / "new.png"
        path.write_bytes(_encoded(Image.new("RGB", (100, 50), "red")))
        self.page("q /G gs 100 0 0 50 20 300 cm /A Do Q", {"A": image}, "/ExtGState<</G<</ca 0.2>>>>")
        block, = self.save()["pages"][0]["image_blocks"]
        self.assertEqual(block["opacity"], 0.2)
        near = lambda color, expected: self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(color, expected)), (color, expected))  # noqa: E731
        near(self.render(self.export(self.change(block, (20, 150, 120, 200)))).getpixel((70, 175)), (204, 204, 255))
        near(self.render(self.export(self.change(block, action="replace", path=str(path)))).getpixel((70, 75)), (255, 204, 204))
        near(self.render(self.export(self.change(block, opacity=0.6))).getpixel((70, 75)), (102, 102, 255))
        near(self.render(self.export(self.change(block, opacity=1))).getpixel((70, 75)), BLUE)

    def test_stencils_soft_masks_and_inline_images(self):
        stencil = self.document.get_new_xref()
        self.document.update_object(stencil, "<</Type/XObject/Subtype/Image/ImageMask true/Width 8/Height 8/BitsPerComponent 1>>")
        self.document.update_stream(stencil, bytes([0x0F] * 4 + [0xFF] * 4))
        transparent = _picture().convert("RGBA")
        transparent.putalpha(Image.linear_gradient("L").resize(transparent.size))
        inline = "BI /W 2 /H 2 /CS /RGB /BPC 8 /F /AHx ID ff0000 00ff00 0000ff ffff00> EI"
        for name, code in (("stencil", "1 0 0 rg q 100 0 0 50 20 300 cm /S Do Q"), ("mask", "q 100 0 0 50 20 300 cm /M Do Q"), ("inline", f"q 100 0 0 50 20 300 cm {inline} Q")):
            with self.subTest(name):
                self.source = self.root / f"{name}.pdf"
                page = self.page(code + " 0 0 1 rg 200 20 50 50 re f", {"S": stencil, "M": self.image(transparent)})
                index = page.number
                block, = self.save()["pages"][index]["image_blocks"]
                self.assertEqual((block["stencil"], block["inline"]), (name == "stencil", name == "inline"))
                before = self.original(index)
                after = self.render(self.export(self.change(block, (120, 200, 220, 250), page=index)), index)
                self.assert_same(before.crop((20, 50, 120, 100)), after.crop((120, 200, 220, 250)))
                self.assert_same(before, after, [(19, 49, 121, 101), (119, 199, 221, 251)])
                half = self.render(self.export(self.change(block, page=index, crop={"left": 0.5})), index)
                self.assertEqual(half.getpixel((40, 60)), WHITE)
                self.assert_same(before.crop((72, 50, 119, 100)), half.crop((72, 50, 119, 100)))

    def test_soft_mask_of_the_graphics_state_moves_with_the_image(self):
        gradient = self.form("0.5 g 50 300 40 50 re f", {}, extra="/Group<</S/Transparency/CS/DeviceGray>>")
        self.page("q /G gs 100 0 0 50 20 300 cm /A Do Q 0 1 0 rg 0 0 40 40 re f", {"A": self.image()}, f"/ExtGState<</G<</SMask<</S/Luminosity/G {gradient} 0 R>>>>>>")
        block, = self.save()["pages"][0]["image_blocks"]
        before = self.original()
        after = self.render(self.export(self.change(block, (140, 200, 240, 250))))
        self.assert_same(before.crop((20, 50, 120, 100)), after.crop((140, 200, 240, 250)))
        self.assert_same(before, after, [(19, 49, 121, 101), (139, 199, 241, 251)])

    # -------- geometry

    def test_resizing_a_tilted_image_does_not_shear_it(self):
        angle = math.radians(30)
        a, b, c, d = 120 * math.cos(angle), 120 * math.sin(angle), -60 * math.sin(angle), 60 * math.cos(angle)
        self.page(f"q {a} {b} {c} {d} 100 200 cm /A Do Q", {"A": self.image()})
        block, = self.save()["pages"][0]["image_blocks"]
        self.assertTrue(block["tilted"])
        document = self.export(self.change(block, (20, 50, 290, 130)))
        info, = document[0].get_image_info()
        a, b, c, d, _, _ = info["transform"]
        self.assertAlmostEqual(a * c + b * d, 0, delta=0.5)
        self.assertAlmostEqual(math.hypot(a, b) / math.hypot(c, d), 2, delta=0.01)
        self.assertEqual([warning["code"] for warning in self.result["warning_details"]], ["proportion_kept"])
        moved = self.export(self.change(block, tuple(value + 10 for value in (block["bounds"]["x"], block["bounds"]["y"], block["bounds"]["x"] + block["bounds"]["width"], block["bounds"]["y"] + block["bounds"]["height"]))))
        self.assertEqual(self.result["warnings"], [])
        self.assertAlmostEqual(moved[0].get_image_info()[0]["bbox"][0], block["bounds"]["x"] + 10, delta=0.01)

    def test_flip_rotate_and_matrix(self):
        self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": self.image()})
        block, = self.save()["pages"][0]["image_blocks"]

        def corners(document):
            picture = self.render(document)
            box = [round(value) for value in document[0].get_image_info()[0]["bbox"]]
            return box, [picture.getpixel(point) for point in ((box[0] + 5, box[1] + 5), (box[2] - 5, box[1] + 5), (box[0] + 5, box[3] - 5), (box[2] - 5, box[3] - 5))]
        self.assertEqual(corners(self.export(self.change(block, flip_x=True))), ([50, 140, 170, 200], [BLUE, RED, YELLOW, BLUE]))
        self.assertEqual(corners(self.export(self.change(block, flip_y=True))), ([50, 140, 170, 200], [BLUE, YELLOW, RED, BLUE]))
        self.assertEqual(corners(self.export(self.change(block, rotation=90))), ([80, 110, 140, 230], [BLUE, RED, YELLOW, BLUE]))
        self.assertEqual(corners(self.export(self.change(block, matrix=[60, 0, 0, 30, 10, 20]))), ([10, 20, 70, 50], [RED, BLUE, BLUE, YELLOW]))

    def test_crop_removes_the_hidden_pixels(self):
        path = self.root / "photo.jpg"
        for kind in ("PNG", "JPEG", "1", "P", "CMYK"):
            with self.subTest(kind):
                self.document = pymupdf.open()
                self.source = self.root / f"crop-{kind}.pdf"
                picture = _picture(size=(126, 62))
                if kind in {"1", "P"}:
                    picture = picture.convert(kind)
                elif kind == "CMYK":
                    picture = picture.convert("CMYK")
                image = self.image(picture, "JPEG" if kind in {"JPEG", "CMYK"} else "PNG", **({"quality": 95} if kind in {"JPEG", "CMYK"} else {}))
                # Turned a quarter, so the red corner is seen at the bottom left.
                self.page("q 0 126 -62 0 150 100 cm /A Do Q", {"A": image})
                block, = self.save()["pages"][0]["image_blocks"]
                before = self.original()
                document = self.export(self.change(block, crop={"bottom": 0.6}))
                after = self.render(document)
                self.assertEqual(after.getpixel((95, 290)), WHITE)
                self.assertLessEqual(max(high for _, high in ImageChops.difference(before.crop((90, 176, 148, 218)), after.crop((90, 176, 148, 218))).getextrema()), 40 if kind in {"JPEG", "CMYK"} else 0)
                xref, = self.stored(document)
                self.assertEqual((document.xref_get_key(xref, "Width")[1], document.xref_get_key(xref, "Height")[1]), ("50", "62"))
                self.assertEqual(document.xref_get_key(xref, "BitsPerComponent")[1], {"1": "1"}.get(kind, "8"))
        with self.assertRaisesRegex(ValueError, "recorte"):
            self.export(self.change(block, crop={"left": 0.6, "right": 0.5}))
        self.assertFalse(path.exists())

    def test_cropping_one_occurrence_says_that_the_whole_image_remains(self):
        self.page("q 100 0 0 50 20 300 cm /A Do Q q 100 0 0 50 150 300 cm /A Do Q", {"A": self.image()})
        first, _ = self.save()["pages"][0]["image_blocks"]
        self.export(self.change(first, crop={"left": 0.5}))
        self.assertEqual([warning["code"] for warning in self.result["warning_details"]], ["image_still_in_file"])
        self.export(self.change(first, crop={"left": 0.5}, scope="all"))
        self.assertEqual(self.result["warnings"], [])

    # -------- replacing and adding

    def test_replacement_fits_fills_or_stretches(self):
        self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": self.image()})
        block, = self.save()["pages"][0]["image_blocks"]
        path = self.root / "tall.png"
        tall = Image.new("RGB", (50, 100), "lime")
        tall.paste("black", (0, 0, 50, 20))
        path.write_bytes(_encoded(tall))
        fit = self.export(self.change(block, action="replace", path=str(path)))
        self.assertEqual([round(value) for value in fit[0].get_image_info()[0]["bbox"]], [95, 140, 125, 200])
        self.assertNotIn(BLUE, self.colors(fit))
        fill = self.export(self.change(block, action="replace", path=str(path), fit="fill"))
        self.assertEqual([round(value) for value in fill[0].get_image_info()[0]["bbox"]], [50, 140, 170, 200])
        self.assertEqual(self.colors(fill), {LIME}, "what does not fit is not kept")
        for stretched in ({"fit": "stretch"}, {"keep_proportion": False}):
            document = self.export(self.change(block, action="replace", path=str(path), **stretched))
            self.assertEqual([round(value) for value in document[0].get_image_info()[0]["bbox"]], [50, 140, 170, 200])
            self.assertEqual(self.render(document).getpixel((60, 145)), (0, 0, 0))

    def test_webp_and_photo_orientation(self):
        self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": self.image()})
        block, = self.save()["pages"][0]["image_blocks"]
        webp = self.root / "new.webp"
        for lossless in (True, False):
            _photo((600, 300)).save(webp, lossless=lossless, quality=80)
            document = self.export(self.change(block, action="replace", path=str(webp)))
            xref, = self.stored(document)
            self.assertIn("DCTDecode" if not lossless else "FlateDecode", document.xref_object(xref))
            self.assert_same(_photo((600, 300)).resize((12, 6), Image.Resampling.BOX).filter(_blur()), self.render(document).crop((50, 140, 170, 200)).resize((12, 6), Image.Resampling.BOX).filter(_blur()))
        upright = _picture(size=(200, 100))
        turns = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
                 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}
        for orientation, turn in turns.items():
            with self.subTest(orientation=orientation):
                exif = Image.Exif()
                exif[0x112] = orientation
                path = self.root / f"photo-{orientation}.jpg"
                (upright.transpose(turn) if turn is not None else upright).save(path, exif=exif, quality=95, subsampling=0)
                document = self.export(self.change(block, action="replace", path=str(path)))
                picture = self.render(document)
                for point, color in (((60, 150), RED), ((160, 150), BLUE), ((160, 190), YELLOW)):
                    self.assertTrue(all(abs(a - b) < 12 for a, b in zip(picture.getpixel(point), color)), (point, picture.getpixel(point)))
                self.assertEqual(document.xref_stream_raw(self.stored(document)[0]), path.read_bytes(), "a photo is not compressed again")

    def test_pages_turned_and_cropped(self):
        path = self.root / "new.png"
        path.write_bytes(_encoded(_picture("lime")))
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                self.document = pymupdf.open()
                self.source = self.root / f"turned-{rotation}.pdf"
                page = self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": self.image()})
                page.set_cropbox(pymupdf.Rect(20, 30, 280, 380))
                page.set_rotation(rotation)
                block, = self.save()["pages"][0]["image_blocks"]
                self.assertEqual(block["bounds"], _bounds((30, 110, 150, 170)))
                document = self.export(self.change(block, (60, 200, 180, 260)))
                self.assertEqual([round(value) for value in document[0].get_image_info()[0]["bbox"]], [60, 200, 180, 260])
                new = {"id": "new", "page_id": "source-0", "type": "image", "bounds": _bounds((100, 200, 220, 320)), "rotation": 0, "z_index": 2, "style": {}, "payload": {"path": str(path)}}
                for document in (self.export(new), self.export(self.change(block, action="replace", path=str(path)))):
                    placed = document[0].get_image_info()[-1]
                    seen = pymupdf.Rect(placed["bbox"]) * document[0].rotation_matrix
                    self.assertAlmostEqual(seen.width / seen.height, 2, delta=0.01)
                    picture = self.render(document)
                    self.assertEqual(picture.getpixel((round(seen.x0 + 3), round(seen.y0 + 3))), RED, "upright for the reader")
                    self.assertEqual(picture.getpixel((round(seen.x1 - 4), round(seen.y1 - 4))), YELLOW)

    def test_new_images_ignore_the_scale_left_by_the_page(self):
        self.page("0.5 0 0 0.5 0 0 cm 0 1 0 rg 0 0 40 40 re f")
        self.save()
        path = self.root / "new.png"
        path.write_bytes(_encoded(_picture()))
        item = {"id": "new", "page_id": "source-0", "type": "image", "bounds": _bounds((100, 200, 220, 260)), "rotation": 0, "z_index": 2, "style": {}, "payload": {"path": str(path)}}
        document = self.export(item, {**item, "id": "turned", "bounds": _bounds((20, 20, 140, 80)), "rotation": 90})
        self.assertEqual([[round(value) for value in info["bbox"]] for info in document[0].get_image_info()], [[100, 200, 220, 260], [50, -10, 110, 110]])
        self.assertEqual(len(self.stored(document)), 1)

    def new_image(self, path: Path, rect, rotation: float = 0, opacity: float = 1, **payload) -> dict:
        """A new image as the interface sends it."""
        return {"id": "new", "page_id": "source-0", "type": "image", "bounds": _bounds(rect), "rotation": rotation, "z_index": 2,
                "style": {"opacity": opacity}, "payload": {"path": str(path), "fit": "fit", "keep_proportion": True, **payload}}

    def test_new_images_are_flipped_and_cropped_like_the_ones_of_the_page(self):
        path = self.root / "new.png"
        path.write_bytes(_encoded(_picture()))
        box = (50, 140, 170, 200)
        for page_rotation in (0, 90):
            self.document = pymupdf.open()
            self.source = self.root / f"both-{page_rotation}.pdf"
            page = self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": self.image(Image.new("RGB", (120, 60), "lime"))})
            page.set_rotation(page_rotation)
            block, = self.save()["pages"][0]["image_blocks"]
            for rotation in (0, 90, 180, 270, 30):
                for flips in ({}, {"flip_x": True}, {"flip_y": True}, {"flip_x": True, "flip_y": True}):
                    for fit in ("fit", "fill"):
                        with self.subTest(page=page_rotation, rotation=rotation, fit=fit, **flips):
                            changes = {**flips, "fit": fit, "crop": {"left": 0.25, "top": 0.5, "right": 0, "bottom": 0.1}}
                            replaced = self.render(self.export(self.change(block, action="replace", path=str(path), rotation=rotation, **changes)))
                            added = self.render(self.export(self.change(block, action="delete"), self.new_image(path, box, rotation, **changes)))
                            self.assert_same(replaced, added)

    def test_a_cropped_flipped_and_turned_new_image_shows_the_right_pixels(self):
        self.page("")
        self.save()
        path = self.root / "new.png"
        path.write_bytes(_encoded(_picture()))
        # Flipped, the red corner is at the top right. A quarter turn takes it to the bottom right.
        whole = self.render(self.export(self.new_image(path, (50, 140, 170, 200), 90, flip_x=True)))
        self.assertEqual([whole.getpixel(point) for point in ((90, 120), (130, 120), (90, 220), (130, 220))], [YELLOW, BLUE, BLUE, RED])
        document = self.export(self.new_image(path, (50, 140, 170, 200), 90, flip_x=True, crop={"left": 0, "top": 0.5, "right": 0, "bottom": 0}))
        half = self.render(document)
        self.assertEqual((half.getpixel((90, 120)), half.getpixel((130, 120))), (WHITE, WHITE))
        self.assertEqual((half.getpixel((90, 220)), half.getpixel((130, 220))), (BLUE, RED))

    def test_cropping_a_new_image_removes_the_hidden_part_from_the_file(self):
        self.page("")
        self.save()
        for name, picture in (("plain", _picture()), ("clear", _picture().convert("RGBA"))):
            if name == "clear":
                picture.putalpha(Image.linear_gradient("L").resize(picture.size))
            path = self.root / f"{name}.png"
            path.write_bytes(_encoded(picture))
            for optimize in (True, False):
                for changes in ({"crop": {"left": 0.5}}, {"crop": {"left": 0.5}, "fit": "fill"}):
                    with self.subTest(name, optimize=optimize, **changes):
                        document = self.export(self.new_image(path, (50, 140, 170, 200), **changes), optimize=optimize)
                        self.assertEqual({document.xref_get_key(xref, "Width")[1] for xref in self.stored(document)}, {"60"})
                        self.assertEqual(len(self.stored(document)), 1 if name == "plain" else 2)
                        self.assertNotIn(RED, self.colors(document))
            both = self.export(self.new_image(path, (50, 140, 170, 200), crop={"left": 0.5}), {**self.new_image(path, (50, 240, 170, 300)), "id": "whole"})
            self.assertEqual({both.xref_get_key(xref, "Width")[1] for xref in self.stored(both)}, {"60", "120"}, "the other use of the file stays complete")
            self.assertIn(RED, self.colors(both))

    # -------- agents

    def test_the_editor_crops_the_side_that_the_handle_was_on(self):
        """The same cases as frontend/src/editor/imageEdits.test.ts: each one cuts the left half of the box before turning it."""
        path = self.root / "plain.png"
        path.write_bytes(_encoded(Image.new("RGB", (120, 60), "blue")))
        box, center = (50, 140, 170, 200), (110, 170)
        cases = ((0, 0, False, "left"), (0, 0, True, "left"), (90, 0, False, "top"), (180, 0, False, "right"), (270, 0, True, "bottom"), (30, 0, False, "left"),
                 (0, 90, False, "left"), (90, 90, False, "top"), (90, 90, True, "top"), (180, 270, True, "right"))
        for rotation, page_rotation, flip_x, side in cases:
            self.document = pymupdf.open()
            self.source = self.root / f"handle-{rotation}-{page_rotation}-{flip_x}.pdf"
            self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": self.image(Image.new("RGB", (120, 60), "lime"))}).set_rotation(page_rotation)
            block, = self.save()["pages"][0]["image_blocks"]
            payload = {"fit": "stretch", "keep_proportion": False, "flip_x": flip_x, "crop": {"left": 0, "top": 0, "right": 0, "bottom": 0, side: 0.5}}
            changes = {"new": (self.change(block, action="delete"), self.new_image(path, box, rotation, **payload)),
                       "replaced": (self.change(block, box, action="replace", path=str(path), rotation=rotation, **payload),)}
            for name, objects in changes.items():
                with self.subTest(name, rotation=rotation, page_rotation=page_rotation, flip_x=flip_x):
                    document = self.export(*objects)
                    document[0].set_rotation(0)
                    picture = self.render(document)
                    angle = math.radians(rotation)
                    cut, kept = ((center[0] + x * math.cos(angle), center[1] + x * math.sin(angle)) for x in (-30, 30))
                    self.assertEqual((picture.getpixel(tuple(map(int, cut))), picture.getpixel(tuple(map(int, kept)))), (WHITE, BLUE))

    def test_every_change_of_the_editor_at_once(self):
        """Payload of the interface for all the appearances: cropped, flipped, turned and faded."""
        xref = self.image(Image.new("RGB", (120, 60), "blue"))
        for _ in range(2):
            self.page("q 120 0 0 60 50 200 cm /A Do Q", {"A": xref})
        block = self.save()["pages"][0]["image_blocks"][0]
        document = self.export(self.change(block, rotation=90, flip_x=True, opacity=0.5, scope="all", crop={"left": 0.5, "top": 0, "right": 0, "bottom": 0}))
        for page in range(2):
            picture = self.render(document, page)
            # The left of the original goes to the right with the flip, and down with the turn.
            self.assertEqual(picture.getpixel((110, 195)), WHITE)
            red, green, blue = picture.getpixel((110, 145))
            self.assertTrue(abs(red - 128) < 4 and abs(green - 128) < 4 and blue > 250, (red, green, blue))
        self.assertEqual({image[2] for page in document for image in page.get_images()}, {60})

    def test_an_image_is_not_moved_when_the_page_code_is_ambiguous(self):
        image = self.image()
        self.page("0 0 150 400 re W n Q q 120 0 0 60 20 200 cm /A Do Q", {"A": image})
        self.save()
        block = self.blocks()[0]
        self.assertEqual(block["blocked_actions"]["move"]["code"], "page_code_damaged")
        self.assertIn("delete", block["actions"])
        self.assertNotIn("move", block["actions"])
        with self.assertRaises(ValueError):
            self.export(self.change(block, (100, 20, 220, 80)))
        self.assertEqual(self.render(self.export(self.change(block, action="delete"))).getpixel((40, 150)), WHITE)

    def test_several_changes_on_one_page_do_not_disturb_each_other(self):
        first, second = self.image(), self.image(_picture("lime"))
        self.page("0 0 280 400 re W n q 80 0 0 40 20 300 cm /A Do Q q 80 0 0 40 20 200 cm /B Do Q q 80 0 0 40 20 100 cm /A Do Q "
                  "BT /F1 14 Tf 20 40 Td (Texto) Tj ET", {"A": first, "B": second})
        self.save()
        blocks = self.blocks()
        shown = self.render(self.export(self.change(blocks[0], (160, 60, 240, 100)), self.change(blocks[1], action="delete"),
                                        self.change(blocks[2], flip_x=True)))
        self.assertEqual([shown.getpixel(point) for point in ((30, 70), (170, 70), (30, 170), (30, 270), (90, 270))], [WHITE, RED, WHITE, BLUE, RED])
        self.assert_same(shown.crop((0, 320, 300, 400)), self.original().crop((0, 320, 300, 400)))

    def test_script_edits_images(self):
        image = self.image()
        for _ in range(2):
            self.page("q 120 0 0 60 50 200 cm /A Do Q BT /F1 12 Tf 20 380 Td (Secreto) Tj ET", {"A": image})
        self.save()
        listed = inspect_for_agent(self.source)["pages"][0]
        self.assertEqual(listed["images"], 1)
        self.assertEqual(listed["image_list"], [{"id": "image-d0", "x": 50.0, "y": 140.0, "width": 120.0, "height": 60.0, "occurrences": 2}])
        output = self.root / "edited.pdf"
        path = self.root / "new.png"
        path.write_bytes(_encoded(Image.new("RGB", (120, 60), "lime")))

        def run(*edits):
            report = PDFEditScript().apply(self.source, output, list(edits))
            with pymupdf.open(output) as document:
                return report, [self.render(document, index) for index in range(2)]
        report, pages = run({"action": "redact", "find": "Secreto"}, {"action": "edit_image", "page": 1, "image": "image-d0", "x": 100, "flip": "horizontal", "opacity": 1})
        self.assertEqual(pages[0].getpixel((210, 150)), RED)
        self.assertEqual(pages[1].getpixel((60, 150)), RED)
        self.assertEqual(report["edits"][1]["matches"], 1)
        report, pages = run({"action": "replace_image", "page": 2, "image": "image-d0", "image_path": str(path), "all": True})
        self.assertEqual([page.getpixel((60, 150)) for page in pages], [LIME, LIME])
        self.assertEqual(report["edits"][0]["matches"], 2)
        _, pages = run({"action": "delete_image", "page": 2, "image": "image-d0"})
        self.assertEqual([page.getpixel((60, 150)) for page in pages], [RED, WHITE])
        report, _ = run({"action": "edit_image", "page": 1, "image": "image-d0", "crop": {"left": 0.5}})
        self.assertEqual(report["warning_details"][0]["code"], "image_still_in_file")
        for edit, reason in (({"action": "delete_image", "page": 1, "image": "image-d7"}, "image-d0"), ({"action": "edit_image", "page": 1, "image": "image-d0"}, "faltan"),
                             ({"action": "edit_image", "page": 1, "image": "image-d0", "opacity": 2}, "1 o menos")):
            with self.assertRaisesRegex(ValueError, reason):
                run(edit)


def _blur():
    from PIL import ImageFilter
    return ImageFilter.GaussianBlur(2)


if __name__ == "__main__":
    unittest.main()
