"""Convierte fotos de documentos en un PDF limpio, como el que daría un escáner."""

from __future__ import annotations

import base64
import contextlib
import io
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import fitz
try:
    import numpy as np
except ImportError:  # pragma: no cover - la edición ligera no lo incluye; se explica al usar la herramienta
    np = None
from PIL import Image, UnidentifiedImageError

from .ocr_engine import OcrSession, OcrUnavailable, OcrWord
from .pdf_tools import PDFTools
from .photo_scan_clean import clean_colour, clean_ink, clean_rim, read_paper, skew_angle
from .photo_scan_detect import CROP_CONFIDENCE, FULL_PHOTO, SURE_CONFIDENCE, find_sheet, order_corners, plane_axes, text_lines


MODES = ("auto", "color", "bw", "photo")
PAGE_SIZES = ("auto", "a4", "letter")

_MM = 72 / 25.4
_A4, _LETTER = (210 * _MM, 297 * _MM), (612.0, 792.0)
_CARD = (85.6 * _MM, 53.98 * _MM)
_RECEIPT_WIDTH = 80 * _MM
_RATIOS = {"a4": 297 / 210, "letter": 11 / 8.5, "card": 85.6 / 53.98}
_LONGEST = 5000  # Más píxeles no mejoran una página a 300 ppp y sí agotan la memoria.
_MAX_PIXELS = 100_000_000  # Solo para formatos que hay que abrir enteros.
_PLAN_SIDE = 2400
_COLOUR_BYTES = 300_000

# Orientación EXIF: cómo sostenía el teléfono quien hizo la foto.
_UPRIGHT = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90,
}

Report = Callable[[int], None]
SessionFactory = Callable[[str], OcrSession]


@dataclass
class Settings:
    mode: str = "auto"
    page_size: str = "auto"
    one_per_photo: bool = False
    two_sided: bool = False
    recognize_text: bool = True
    language: str = "auto"
    order: list[str] = field(default_factory=list)
    photos: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Page:
    """Una hoja lista para el PDF, con los datos que la persona puede revisar."""

    image: np.ndarray
    corners: tuple[tuple[float, float], ...]
    confidence: float
    found: bool
    mode: str
    sheet: str
    rotation: int
    width: int
    height: int
    notes: list[str]


# ------------------------------------------------------------------ ajustes
def read_settings(params: dict[str, Any]) -> Settings:
    """Comprueba los ajustes una sola vez, antes de abrir la primera foto."""
    mode, size = str(params.get("scan_mode") or "auto"), str(params.get("page_size") or "auto")
    if mode not in MODES:
        raise ValueError(f"Modo no válido: «{mode}». Usa uno de estos: {', '.join(MODES)}.")
    if size not in PAGE_SIZES:
        raise ValueError(f"Tamaño de página no válido: «{size}». Usa uno de estos: {', '.join(PAGE_SIZES)}.")
    photos = params.get("photos") or []
    order = params.get("order") or []
    if not isinstance(photos, list) or not all(isinstance(entry, dict) and str(entry.get("file") or "") for entry in photos):
        raise ValueError("«photos» debe ser una lista de objetos, cada uno con «file».")
    if not isinstance(order, list):
        raise ValueError("«order» debe ser una lista de archivos.")
    for entry in photos:
        name = Path(str(entry["file"])).name
        if entry.get("mode") not in (None, *MODES):
            raise ValueError(f"{name}: modo no válido: «{entry['mode']}».")
        if entry.get("rotation") not in (None, 0, 90, 180, 270):
            raise ValueError(f"{name}: el giro debe ser 0, 90, 180 o 270.")
        if entry.get("corners") is not None:
            _check_corners(entry["corners"], name)
    return Settings(
        mode, size, bool(params.get("one_per_photo", False)), bool(params.get("two_sided", False)), bool(params.get("recognize_text", True)),
        str(params.get("ocr_language") or "auto"), [str(item) for item in order], photos,
    )


def _check_corners(corners: Any, name: str) -> None:
    try:
        points = np.array(corners, dtype=float)
    except (TypeError, ValueError):
        points = np.empty(0)
    if points.shape != (4, 2) or not np.isfinite(points).all() or points.min() < -1e-6 or points.max() > 1 + 1e-6:
        raise ValueError(f"{name}: las esquinas deben ser cuatro pares [x, y] entre 0 y 1.")
    sides = np.roll(points, -1, axis=0) - points
    following = np.roll(sides, -1, axis=0)
    turns = sides[:, 0] * following[:, 1] - sides[:, 1] * following[:, 0]
    if not ((turns > 1e-5).all() or (turns < -1e-5).all()):
        raise ValueError(f"{name}: las cuatro esquinas se cruzan o están demasiado juntas.")


def _matches(reference: str, path: Path) -> bool:
    normal = lambda value: os.path.normcase(os.path.normpath(value))  # noqa: E731
    return normal(reference) == normal(str(path)) or normal(reference) == normal(path.name)


def _arrange(files: list[Path], settings: Settings) -> tuple[list[tuple[Path, dict[str, Any]]], list[str]]:
    """Fotos en su orden final con sus correcciones, sin las excluidas, y avisos de lo que no se entendió."""
    remaining, arranged, warnings = list(files), [], []
    for reference in settings.order:
        match = next((path for path in remaining if _matches(reference, path)), None)
        if match is not None:
            arranged.append(match)
            remaining.remove(match)
        elif not any(_matches(reference, path) for path in files):
            warnings.append(f"«{Path(reference).name}» está en «order», pero no es una de las fotos.")
    arranged.extend(remaining)
    for entry in settings.photos:
        if not any(_matches(str(entry["file"]), path) for path in files):
            warnings.append(f"«{Path(str(entry['file'])).name}» tiene correcciones, pero no es una de las fotos.")
    result = []
    for path in arranged:
        own = next((entry for entry in settings.photos if _matches(str(entry["file"]), path)), {})
        if not own.get("exclude"):
            result.append((path, own))
    return result, warnings


# ------------------------------------------------------------------ lectura
def load_photo(path: Path, longest: int = _LONGEST) -> tuple[np.ndarray, Optional[float], list[str]]:
    """Foto derecha en BGR, su distancia focal equivalente si consta, y avisos. Los demás metadatos se quedan aquí."""
    cv2 = _cv2()
    notes: list[str] = []
    try:
        source = Image.open(path)
    except Image.DecompressionBombError:
        if path.suffix.lower() in {".jpg", ".jpeg", ".jfif"}:
            # Teléfonos de 200 MP: el JPEG se puede leer ya reducido, sin abrirlo entero.
            reduced = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_REDUCED_COLOR_4)
            if reduced is not None:
                return _reduce(reduced, longest), None, notes
        raise ValueError("La imagen es demasiado grande para abrirla. Guarda una copia más pequeña.") from None
    except UnidentifiedImageError:
        if path.suffix.lower() in {".heic", ".heif"}:
            raise ValueError(
                "Las fotos HEIC del iPhone todavía no se pueden abrir aquí. Compártela o expórtala como JPG. "
                "Para que las próximas salgan así: Ajustes → Cámara → Formatos → «El más compatible»."
            ) from None
        raise ValueError("No se pudo leer la foto. Puede estar dañada o no ser una imagen.") from None
    try:
        with source:
            if getattr(source, "n_frames", 1) > 1:
                notes.append(f"El archivo tiene {source.n_frames} imágenes y solo se usó la primera.")
            exif = source.getexif()
            focal = exif.get_ifd(0x8769).get(0xA405)
            profile = source.info.get("icc_profile")
            if source.format == "JPEG":
                source.draft("RGB", (longest, longest) if max(source.size) > longest else source.size)
            if source.width * source.height > _MAX_PIXELS:
                raise ValueError("La imagen es demasiado grande para abrirla. Guarda una copia más pequeña.")
            if source.mode.startswith(("I", "F")):
                values = np.asarray(source, np.float32)
                top = 65535.0 if values.max() > 255 else 255.0
                picture = Image.fromarray(np.clip(values * (255 / top), 0, 255).astype(np.uint8))
            else:
                picture = source
            if "A" in picture.getbands() or "transparency" in picture.info:
                clear = picture.convert("RGBA")
                picture = Image.new("RGB", clear.size, "white")
                picture.paste(clear, mask=clear.getchannel("A"))
            picture = picture.convert("RGB")
            orientation = exif.get(0x0112, 1)
    except OSError as exc:
        raise ValueError("La foto está incompleta o dañada.") from exc
    if max(picture.size) > longest:
        picture.thumbnail((longest, longest), Image.Resampling.BOX)
    if orientation in _UPRIGHT:
        picture = picture.transpose(_UPRIGHT[orientation])
    picture = _to_srgb(picture, profile)
    return cv2.cvtColor(np.asarray(picture), cv2.COLOR_RGB2BGR), float(focal) if focal else None, notes


def _to_srgb(picture: Image.Image, profile: Optional[bytes]) -> Image.Image:
    if not profile or b"sRGB" in profile:
        return picture
    try:
        from PIL import ImageCms

        return ImageCms.profileToProfile(picture, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB")) or picture
    except Exception:  # noqa: BLE001 - un perfil dañado solo cambia un poco el tono
        return picture


def _cv2() -> Any:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("Esta edición de la aplicación no incluye el componente que lee fotos de documentos. Usa la edición completa.") from exc
    return cv2


def _reduce(image: np.ndarray, longest: int) -> np.ndarray:
    scale = longest / max(image.shape[:2])
    return _cv2().resize(image, None, fx=scale, fy=scale, interpolation=_cv2().INTER_AREA) if scale < 1 else image


# ------------------------------------------------------------------ una foto
def process_photo(
    image: np.ndarray, settings: Settings, own: dict[str, Any], focal: Optional[float] = None, session: Optional[OcrSession] = None,
) -> Page:
    """Endereza, gira y limpia una foto. Lo que la persona fijó no se vuelve a decidir."""
    cv2 = _cv2()
    mode = own.get("mode") or settings.mode
    notes: list[str] = []
    height, width = image.shape[:2]
    given = own.get("corners")
    if given is not None:
        corners = tuple((float(x), float(y)) for x, y in order_corners(given))
        found, confidence = not _is_full(corners), 1.0
    elif mode == "photo":
        corners, found, confidence = FULL_PHOTO, False, 1.0
    else:
        sheet = find_sheet(image)
        corners, found, confidence = sheet.corners, sheet.found, sheet.confidence
        if not found:
            notes.append("No se vieron con claridad los cuatro bordes de la hoja. Se usó la foto completa.")
        elif confidence < SURE_CONFIDENCE:
            notes.append("Los bordes de la hoja no estaban muy claros. Revisa que no falte nada.")

    kind = "free"
    if found:
        quad = np.array(corners, np.float64) * (width, height)
        ratio = _proportion(quad, width, height, focal)
        kind, ratio = _classify(ratio, settings.two_sided)
        flat = _straighten(image, quad, ratio)
    else:
        flat = image

    if mode == "auto":
        mode = "color" if _looks_like_document(flat, found) else "photo"
        if mode == "photo" and not found:
            notes = ["No parece haber un documento en la foto. Se dejó sin cambios."]
    if not found and mode != "photo":
        angle = skew_angle(flat)
        if angle:
            flat = _turn_slightly(flat, angle)

    rotation = own.get("rotation")
    if rotation is None:
        rotation = 0
        if session is not None and mode != "photo":
            rotation = find_rotation(session, flat)
    if rotation:
        flat = cv2.rotate(flat, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[rotation])
    if kind == "card" and flat.shape[0] > flat.shape[1] and not settings.two_sided:
        # De pie, esta proporción también es la de una hoja oficio: no se encoge al tamaño de una tarjeta.
        kind = "free"

    flat = _limit_pixels(flat, kind, mode)
    if mode == "color":
        flat = clean_colour(flat, read_paper(flat), keep_tint=kind == "card")
        if found and kind != "card":
            clean_rim(flat)
    elif mode == "bw":
        flat = clean_ink(flat, read_paper(flat))
    return Page(flat, corners, confidence, found, mode, kind, rotation, width, height, notes)


def _is_full(corners: Any) -> bool:
    return bool(np.abs(np.array(corners) - np.array(FULL_PHOTO)).max() < 0.004)


def _proportion(quad: np.ndarray, width: int, height: int, focal: Optional[float]) -> float:
    """Ancho entre alto de la hoja real, descontando la perspectiva."""
    longest = max(width, height)
    lens = longest * (focal / 36 if focal and 10 <= focal <= 300 else 0.75)
    across, down = plane_axes(quad[None], width, height, lens)
    ratio = float(np.linalg.norm(across) / max(np.linalg.norm(down), 1e-9))
    sides = np.linalg.norm(np.roll(quad, -1, axis=0) - quad, axis=1)
    simple = float((sides[0] + sides[2]) / max(sides[1] + sides[3], 1e-9))
    return ratio if np.isfinite(ratio) and 0.5 < ratio / simple < 2 else simple


def _classify(ratio: float, two_sided: bool) -> tuple[str, float]:
    long = max(ratio, 1 / ratio)
    kind = "receipt" if long > 2.1 else "free"
    distance, nearest = min((abs(long / value - 1), name) for name, value in _RATIOS.items())
    if two_sided and abs(long / _RATIOS["card"] - 1) < 0.1:
        kind, long = "card", _RATIOS["card"]
    elif distance < 0.035:
        kind, long = nearest, _RATIOS[nearest]
    return kind, long if ratio >= 1 else 1 / long


def _straighten(image: np.ndarray, quad: np.ndarray, ratio: float) -> np.ndarray:
    cv2 = _cv2()
    sides = np.linalg.norm(np.roll(quad, -1, axis=0) - quad, axis=1)
    wide, tall = max(sides[0], sides[2]), max(sides[1], sides[3])
    wide, tall = (wide, wide / ratio) if wide / tall > ratio else (tall * ratio, tall)
    scale = min(1.0, _LONGEST / max(wide, tall))
    wide, tall = max(16, round(wide * scale)), max(16, round(tall * scale))
    target = np.array([[0, 0], [wide, 0], [wide, tall], [0, tall]], np.float32)
    matrix = cv2.getPerspectiveTransform(quad.astype(np.float32), target)
    return cv2.warpPerspective(image, matrix, (wide, tall), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _turn_slightly(image: np.ndarray, angle: float) -> np.ndarray:
    """Gira sin perder las puntas: la imagen crece lo necesario."""
    cv2 = _cv2()
    height, width = image.shape[:2]
    sine, cosine = abs(math.sin(math.radians(angle))), abs(math.cos(math.radians(angle)))
    wide, tall = math.ceil(width * cosine + height * sine), math.ceil(width * sine + height * cosine)
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
    matrix[:, 2] += ((wide - width) / 2, (tall - height) / 2)
    return cv2.warpAffine(image, matrix, (wide, tall), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _looks_like_document(flat: np.ndarray, found: bool) -> bool:
    small = _reduce(flat, 1600)
    share = read_paper(small).share
    return share > 0.3 if found else share > 0.5 and text_lines(small) >= 3


def _limit_pixels(image: np.ndarray, kind: str, mode: str) -> np.ndarray:
    """200 ppp en color y 300 en blanco y negro; lo pequeño guarda más detalle porque se suele ampliar."""
    if kind == "card":
        longest = 1700
    elif kind == "receipt":
        longest = 3600
    else:
        longest = {"bw": 3508, "photo": 2600}.get(mode, 2339)
    return _reduce(image, longest)


# ------------------------------------------------------------------ sentido de lectura
def find_rotation(session: OcrSession, image: np.ndarray) -> int:
    """Giro que deja el texto derecho. Sin pruebas claras devuelve 0: la foto se queda como estaba."""
    cv2 = _cv2()
    small = _reduce(image, 1700)
    scores: dict[int, float] = {}
    codes = {0: None, 180: cv2.ROTATE_180, 90: cv2.ROTATE_90_CLOCKWISE, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
    with tempfile.TemporaryDirectory(prefix="everend-scan-") as folder:
        for angle, code in codes.items():
            target = Path(folder) / f"{angle}.png"
            Image.fromarray(cv2.cvtColor(small if code is None else cv2.rotate(small, code), cv2.COLOR_BGR2RGB)).save(target, compress_level=1)
            scores[angle] = reading_score(session.recognize(target))
    best = max(scores, key=lambda angle: scores[angle])
    return best if scores[best] >= 20 and scores[best] > 1.5 * scores[0] else 0


def reading_score(words: list[OcrWord]) -> float:
    """Cuánto parece texto de verdad: al revés, el motor devuelve trozos cortos y mezclas de signos."""
    total = 0.0
    for word in words:
        letters = sum(character.isalpha() for character in word.text)
        ideograms = any(ord(character) > 0x2E7F for character in word.text)
        if ideograms:
            total += letters
        elif letters >= 4 and letters >= 0.8 * len(word.text) and word.width > word.height:
            # En una palabra leída bien las mayúsculas están al principio o en toda ella.
            tail = [character for character in word.text[1:] if character.isalpha()]
            if all(character.islower() for character in tail) or word.text.isupper():
                total += letters
    return total


# ------------------------------------------------------------------ PDF
def _encode(page: Page) -> bytes:
    """JPEG sin metadatos, o PNG de un bit para blanco y negro."""
    cv2 = _cv2()
    if page.mode == "bw":
        buffer = io.BytesIO()
        Image.fromarray(page.image).convert("1", dither=Image.Dither.NONE).save(buffer, "PNG", optimize=True)
        return buffer.getvalue()
    data = b""
    for quality in (82, 74, 66, 58, 50):
        data = cv2.imencode(".jpg", page.image, [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_OPTIMIZE, 1])[1].tobytes()
        if len(data) <= _COLOUR_BYTES * (2 if page.mode == "photo" else 1):
            break
    return data


def _natural_size(page: Page) -> tuple[float, float]:
    """Medidas de la hoja real en puntos, tumbada si la imagen es más ancha que alta."""
    tall, wide = page.image.shape[:2]
    long = max(tall, wide) / min(tall, wide)
    if page.sheet in {"a4", "letter"}:
        size = _A4 if page.sheet == "a4" else _LETTER
    elif page.sheet == "card":
        size = _CARD[::-1]
    elif page.sheet == "receipt":
        size = (_RECEIPT_WIDTH, _RECEIPT_WIDTH * long)
    else:
        short = min(_A4[0], _A4[1] / long)
        size = (short, short * long)
    return size if tall >= wide else (size[1], size[0])


def _centered(area: fitz.Rect, size: tuple[float, float], grow: bool) -> fitz.Rect:
    scale = min(area.width / size[0], area.height / size[1])
    scale = scale if grow else min(1.0, scale)
    wide, tall = size[0] * scale, size[1] * scale
    left, top = area.x0 + (area.width - wide) / 2, area.y0 + (area.height - tall) / 2
    return fitz.Rect(left, top, left + wide, top + tall)


def _add_pages(document: fitz.Document, group: list[tuple[Page, bytes]], page_size: str) -> None:
    """Una hoja por página, o las dos caras de una tarjeta en la misma."""
    if len(group) == 2:
        paper = _LETTER if page_size == "letter" else _A4
        target = document.new_page(width=paper[0], height=paper[1])
        margin = 10 * _MM
        for index, (page, data) in enumerate(group):
            half = fitz.Rect(margin, margin + index * paper[1] / 2, paper[0] - margin, (index + 1) * paper[1] / 2 - margin)
            target.insert_image(_centered(half, _natural_size(page), grow=False), stream=data)
        return
    page, data = group[0]
    size = _natural_size(page)
    if page_size == "auto" and page.sheet != "card":
        target = document.new_page(width=size[0], height=size[1])
        target.insert_image(target.rect, stream=data)
        return
    paper = _LETTER if page_size == "letter" else _A4
    real_size = page.sheet in {"card", "receipt"}
    if size[0] > size[1] and not real_size:
        paper = (paper[1], paper[0])
    target = document.new_page(width=paper[0], height=paper[1])
    target.insert_image(_centered(target.rect, size, grow=not real_size), stream=data, keep_proportion=False)


class _Reader:
    """El motor de texto, si existe. Que falte o se detenga nunca impide crear el PDF."""

    def __init__(self, wanted: bool, language: str, factory: SessionFactory) -> None:
        self.session: Optional[OcrSession] = None
        self.reason = ""
        if wanted:
            try:
                self.session = factory(language)
            except OcrUnavailable as exc:
                self.reason = str(exc)
            except (OSError, ValueError) as exc:
                self.reason = f"El reconocimiento de texto no está disponible: {exc}"

    def drop(self, reason: Exception) -> None:
        self.close()
        self.session, self.reason = None, str(reason)

    def close(self) -> None:
        if self.session is not None:
            self.session.close()

    def __enter__(self) -> "_Reader":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _open_and_process(path: Path, own: dict[str, Any], settings: Settings, reader: _Reader, longest: int) -> Page:
    image, focal, notes = load_photo(path, longest)
    try:
        page = process_photo(image, settings, own, focal, reader.session)
    except (RuntimeError, OSError, ValueError) as exc:
        if reader.session is None:
            raise
        # El motor de texto se detuvo: se sigue sin él.
        reader.drop(exc)
        page = process_photo(image, settings, own, focal, None)
    page.notes[:0] = notes
    return page


def _publish(document: fitz.Document, output: Path, reader: _Reader, settings: Settings, token: Any, progress: Report) -> int:
    """Guarda el PDF y, si se puede, su capa de texto. Devuelve cuántas palabras se reconocieron."""
    document.set_metadata({})
    if reader.session is None:
        document.save(output, garbage=3, deflate=True)
        return 0
    with tempfile.TemporaryDirectory(prefix="everend-scan-") as folder:
        plain = Path(folder) / "paginas.pdf"
        document.save(plain, garbage=3, deflate=True)
        try:
            details = PDFTools.ocr_pdf(plain, output, settings.language, False, progress, token, lambda _language: contextlib.nullcontext(reader.session))
            if details["words"]:
                return int(details["words"])
        except Exception as exc:  # noqa: BLE001 - sin texto reconocido, el PDF sigue siendo útil
            token.raise_if_cancelled()
            reader.drop(exc)
        document.save(output, garbage=3, deflate=True)
    return 0


def scan_to_pdf(
    files: list[Path], params: dict[str, Any], new_output: Callable[[str], Path], report: Report, token: Any,
    status: Callable[[str], None] = lambda _message: None, session_factory: SessionFactory = OcrSession,
) -> tuple[list[Path], dict[str, Any]]:
    """Crea los PDF. ``new_output`` recibe el nombre de la foto y da una ruta libre."""
    _cv2()
    settings = read_settings(params)
    photos, warnings = _arrange(files, settings)
    if not photos:
        raise ValueError("Todas las fotos están excluidas. Deja al menos una.")
    items: list[dict[str, Any]] = []
    outputs: list[Path] = []
    words = 0
    share = 60 if settings.recognize_text else 95
    with _Reader(settings.recognize_text, settings.language, session_factory) as reader:
        document = fitz.open()
        try:
            waiting: list[tuple[Page, bytes, dict[str, Any]]] = []

            def flush() -> None:
                if waiting:
                    _add_pages(document, [(page, data) for page, data, _ in waiting], settings.page_size)
                    waiting.clear()

            def finish(source: Path, produced: list[dict[str, Any]], ocr_progress: Report) -> None:
                nonlocal document, words
                output = new_output(source.stem)
                try:
                    words += _publish(document, output, reader, settings, token, ocr_progress)
                    token.raise_if_cancelled()
                except BaseException:
                    output.unlink(missing_ok=True)
                    raise
                outputs.append(output)
                for item in produced:
                    item["output_files"] = [str(output)]
                document.close()
                document = fitz.open()

            for index, (path, own) in enumerate(photos):
                token.raise_if_cancelled()
                status(f"({index + 1}/{len(photos)}) {path.name}")
                item: dict[str, Any] = {"input": str(path), "status": "completed", "output_files": [], "error": None}
                items.append(item)
                try:
                    page = _open_and_process(path, own, settings, reader, _LONGEST)
                    data = _encode(page)
                    page.image = page.image[:, :, :1] if page.image.ndim == 3 else page.image  # Solo se necesitan sus medidas.
                except Exception as exc:  # noqa: BLE001 - una foto dañada no detiene a las demás
                    token.raise_if_cancelled()
                    item.update(status="failed", error=str(exc))
                    status(f"No se pudo usar {path.name}: {exc}")
                    continue
                item.update(mode=page.mode, sheet=page.sheet, cropped=page.found, rotation=page.rotation)
                if page.notes:
                    item["warnings"] = page.notes
                waiting.append((page, data, item))
                last = index == len(photos) - 1
                if len(waiting) == (2 if settings.two_sided else 1):
                    produced = [entry[2] for entry in waiting]
                    flush()
                    if settings.one_per_photo:
                        finish(path if not settings.two_sided else Path(produced[0]["input"]), produced, lambda _value: None)
                report(int((index + 1) * (95 if settings.one_per_photo and not last else share) / len(photos)))
            if waiting:
                produced = [entry[2] for entry in waiting]
                warnings.append(f"«{Path(produced[0]['input']).name}» quedó sin pareja y ocupa una página sola.")
                flush()
                if settings.one_per_photo:
                    finish(Path(produced[0]["input"]), produced, lambda _value: None)
            done = [item for item in items if item["status"] == "completed"]
            if not done:
                raise RuntimeError(items[0]["error"] if len(items) == 1 else "No se pudo usar ninguna foto.\n" + "\n".join(f"{Path(item['input']).name}: {item['error']}" for item in items))
            if not settings.one_per_photo:
                if settings.recognize_text and reader.session is not None:
                    status("Reconociendo texto…")
                finish(Path(done[0]["input"]), done, lambda value: report(share + int(value * (98 - share) / 100)))
        finally:
            document.close()
        failed = [item for item in items if item["status"] == "failed"]
        metadata: dict[str, Any] = {"photos": len(done), "words": words}
        if reader.reason:
            warnings.append(f"El PDF se creó sin texto que se pueda buscar. {reader.reason}")
        # Los resultados se muestran foto por foto solo si hay algo distinto que contar de cada una.
        if failed or settings.one_per_photo:
            metadata.update(items=items, failed_count=len(failed), completed_count=len(done))
            if warnings:
                done[0]["warnings"] = [*done[0].get("warnings", []), *warnings]
        else:
            warnings.extend(f"{Path(item['input']).name}: {note}" for item in done for note in item.get("warnings", []))
        if warnings:
            metadata["warnings"] = warnings
    return outputs, metadata


# ------------------------------------------------------------------ propuesta
def _picture(image: np.ndarray, longest: int) -> str:
    data = _cv2().imencode(".jpg", _reduce(image, longest), [_cv2().IMWRITE_JPEG_QUALITY, 72])[1]
    return "data:image/jpeg;base64," + base64.b64encode(data.tobytes()).decode("ascii")


def _proposals(photos: list[tuple[Path, dict[str, Any]]], settings: Settings, reader: _Reader, pictures: bool) -> Iterator[dict[str, Any]]:
    for path, own in photos:
        entry: dict[str, Any] = {"file": str(path), "name": path.name}
        try:
            image, focal, notes = load_photo(path, _PLAN_SIDE)
            try:
                page = process_photo(image, settings, own, focal, reader.session)
            except (RuntimeError, OSError) as exc:
                if reader.session is None:
                    raise
                reader.drop(exc)
                page = process_photo(image, settings, own, focal, None)
        except Exception as exc:  # noqa: BLE001 - la propuesta explica cada foto que no se puede usar
            yield {**entry, "error": str(exc)}
            continue
        entry.update(
            corners=[list(point) for point in page.corners], confidence=page.confidence, found=page.found, mode=page.mode, sheet=page.sheet,
            rotation=page.rotation, width=page.width, height=page.height,
            needs_review=own.get("corners") is None and page.mode != "photo" and page.confidence < SURE_CONFIDENCE,
        )
        if notes:
            entry["only_first_image"] = True
        if notes or page.notes:
            entry["notes"] = [*notes, *page.notes]
        if pictures:
            entry.update(before=_picture(image, 240), after=_picture(page.image, 720))
        yield entry


def plan_scan(files: list[Path], params: dict[str, Any], report: Report, token: Any, session_factory: SessionFactory = OcrSession) -> dict[str, Any]:
    """Qué se haría con cada foto. Con ``preview_only`` no lleva imágenes, porque ese resultado sí se guarda en el historial."""
    _cv2()
    settings = read_settings(params)
    photos, warnings = _arrange(files, settings)
    result: list[dict[str, Any]] = []
    with _Reader(settings.recognize_text, settings.language, session_factory) as reader:
        token.raise_if_cancelled()
        for entry in _proposals(photos, settings, reader, not params.get("preview_only")):
            result.append(entry)
            report(int(len(result) * 100 / len(photos)))
            token.raise_if_cancelled()
        text = {"wanted": settings.recognize_text, "available": reader.session is not None, "reason": reader.reason}
    plan: dict[str, Any] = {"photos": result, "text": text, "crop_confidence": CROP_CONFIDENCE}
    if warnings:
        plan["warnings"] = warnings
    return plan
