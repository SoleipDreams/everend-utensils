"""Fotos inventadas de documentos: una página dibujada, vista por una cámara sobre una mesa.

Las esquinas verdaderas se conocen, así que se puede medir el error. Lo usan las pruebas y measure_photo_scan.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import fitz
import numpy as np


LINES = [
    "Acta de la reunión del grupo de lectura", "Asistentes: Marta Ejemplo, Luis Prueba y Carla Muestra",
    "La biblioteca abre de lunes a viernes entre las nueve y las seis.",
    "El inventario tiene 1482 libros, 96 revistas y 37 mapas antiguos.",
    "Se propone comprar estantes nuevos para la sala del segundo piso.",
    "Cada persona puede llevar tres libros durante quince días.",
    "La lista de espera se publica en la entrada cada semana.",
    "El próximo encuentro será el martes 14 a las cuatro de la tarde.",
    "Los gastos del mes suman 315.40 y quedan pendientes dos facturas.",
    "Carla prepara el cartel y Luis confirma el horario con la escuela.",
]


def draw_page(kind: str = "a4", seed: int = 0) -> tuple[np.ndarray, str]:
    """Imagen BGR de la página a unos 200 ppp y el texto que lleva escrito."""
    sizes = {"a4": (595, 842), "letter": (612, 792), "card": (243, 153), "receipt": (227, 700)}
    width, height = sizes[kind]
    document = fitz.open()
    page = document.new_page(width=width, height=height)
    words: list[str] = []

    def write(x: float, y: float, text: str, size: float, color=(0.1, 0.1, 0.12)) -> None:
        page.insert_text((x, y), text, fontsize=size, color=color)
        words.append(text)

    if kind == "card":
        page.draw_rect(page.rect, fill=(0.80, 0.88, 0.95), color=None)
        page.draw_rect((0, 0, width, 30), fill=(0.15, 0.35, 0.6), color=None)
        write(12, 20, "CARNET DE BIBLIOTECA", 12, (1, 1, 1))
        page.draw_rect((12, 42, 70, 118), fill=(0.55, 0.5, 0.48), color=None)
        page.draw_circle((41, 72), 15, fill=(0.85, 0.72, 0.62), color=None)
        for index, text in enumerate(("Marta Ejemplo Prueba", "Socia 004 512", "Vence 12 2031")):
            write(82, 58 + index * 22, text, 11)
    elif kind == "receipt":
        write(50, 40, "TIENDA DE EJEMPLO", 12)
        for index in range(20):
            write(16, 80 + index * 24, f"Producto {index + 1:02d}", 10)
            write(165, 80 + index * 24, f"{(index * 37 + seed * 11) % 90 + 5}.50", 10)
        write(16, 600, "TOTAL A PAGAR 684.00", 13)
    else:
        write(60, 80, LINES[seed % 2], 18)
        page.draw_rect((60, 95, width - 60, 98), fill=(0.75, 0.2, 0.2), color=None)
        for index in range(24):
            write(60, 130 + index * 24, LINES[(index * 3 + seed) % len(LINES)], 11.5)
        page.draw_rect((60, 715, 200, 760), fill=(0.2, 0.55, 0.4), color=None)
        write(70, 742, "Aprobado por todos", 11, (1, 1, 1))
        page.draw_rect((330, 705, width - 60, 760), color=(0.2, 0.2, 0.2))
    zoom = 3.4 if kind == "card" else 200 / 72
    pixels = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    image = np.frombuffer(pixels.samples, np.uint8).reshape(pixels.height, pixels.width, 3)[:, :, ::-1].copy()
    document.close()
    return image, " ".join(words)


def _noise(rng: np.random.Generator, width: int, height: int, cell: tuple[float, float]) -> np.ndarray:
    grid = rng.normal(0, 1, (max(2, round(height / cell[1])), max(2, round(width / cell[0])))).astype(np.float32)
    return cv2.resize(grid, (width, height), interpolation=cv2.INTER_CUBIC)


def table(kind: str, width: int, height: int, rng: np.random.Generator) -> np.ndarray:
    unit = max(width, height) / 1600
    base = {"wood": (70, 105, 150), "dark": (48, 45, 44), "white": (214, 218, 220), "cloth": (120, 95, 80), "marble": (190, 190, 192)}[kind]
    image = np.ones((height, width, 3), np.float32) * np.array(base, np.float32)
    if kind == "wood":
        image += (_noise(rng, width, height, (260 * unit, 5 * unit)) * 14 + _noise(rng, width, height, (900 * unit, 60 * unit)) * 14)[:, :, None]
        for y in range(int(180 * unit), height, int(420 * unit)):
            cv2.line(image, (0, y), (width, y + int(10 * unit)), (35, 55, 85), max(2, round(4 * unit)))
    elif kind == "cloth":
        yy, xx = np.mgrid[0:height, 0:width]
        image += ((np.sin(xx / (5 * unit)) + np.sin(yy / (5 * unit))) * 9)[:, :, None]
        image += (_noise(rng, width, height, (200 * unit, 200 * unit)) * 10)[:, :, None]
    elif kind == "marble":
        veins = abs(_noise(rng, width, height, (180 * unit, 140 * unit)))
        image -= (np.clip(0.12 - veins, 0, 1) * 320)[:, :, None]
    else:
        image += (_noise(rng, width, height, (120 * unit, 120 * unit)) * 3)[:, :, None]
    return image


@dataclass
class Photo:
    image: np.ndarray
    corners: np.ndarray  # Fracciones, desde la esquina de arriba a la izquierda de la página.
    text: str
    sheet: np.ndarray


def take_photo(
    page: np.ndarray, text: str = "", background: str = "wood", size: tuple[int, int] = (1200, 1600), tilt: tuple[float, float] = (12, -8),
    roll: float = 4, fill: float = 0.8, light: float = 1.0, shadow: str = "", blur: float = 0.0, noise: float = 2.5, finger: bool = False,
    shift: tuple[float, float] = (0, 0), seed: int = 1,
) -> Photo:
    rng = np.random.default_rng(seed)
    width, height = size
    tall, wide = page.shape[:2]
    focal = 0.75 * max(size)
    rx, ry, rz = (math.radians(value) for value in (*tilt, roll))
    rotation = (
        np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
        @ np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
        @ np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    )
    turned = np.abs(rotation[:2, :2]) @ np.array([wide, tall])
    distance = focal * max(turned[0] / (width * fill), turned[1] / (height * fill))
    camera = np.array([[focal, 0, width / 2 + shift[0] * width], [0, focal, height / 2 + shift[1] * height], [0, 0, 1]])
    pose = np.column_stack([rotation[:, 0], rotation[:, 1], np.array([0, 0, distance])])
    matrix = camera @ pose @ np.array([[1, 0, -wide / 2], [0, 1, -tall / 2], [0, 0, 1]])
    outline = np.array([[0, 0], [wide, 0], [wide, tall], [0, tall]], np.float32)
    corners = cv2.perspectiveTransform(outline[None], matrix)[0]

    unit = max(size) / 1600
    scene = table(background, width, height, rng)
    # Sombra fina que toda hoja deja sobre la mesa.
    contact = np.zeros((height, width), np.float32)
    cv2.fillConvexPoly(contact, (corners + 4 * unit).astype(np.int32), 1.0)
    scene *= 1 - 0.35 * cv2.GaussianBlur(contact, (0, 0), 5 * unit)[:, :, None]
    reduction = np.linalg.norm(corners[1] - corners[0]) / wide
    source = cv2.GaussianBlur(page, (0, 0), 0.45 / reduction) if reduction < 0.8 else page
    warped = cv2.warpPerspective(source, matrix, size, flags=cv2.INTER_LINEAR).astype(np.float32) * 0.94
    mask = cv2.warpPerspective(np.full((tall, wide), 255, np.uint8), matrix, size, flags=cv2.INTER_LINEAR).astype(np.float32)[:, :, None] / 255
    scene = scene * (1 - mask) + warped * mask

    if finger:
        middle = (corners[3] + corners[0]) / 2
        inward = corners.mean(axis=0) - middle
        tip = middle + inward / np.linalg.norm(inward) * 45 * unit
        cv2.line(scene, tuple(map(int, middle - inward * 0.9)), tuple(map(int, tip)), (125, 160, 205), int(85 * unit), cv2.LINE_AA)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    lighting = 1.0 - 0.22 * (xx / width) - 0.12 * (yy / height)
    if shadow:
        edge = (xx / width) * 0.9 + (yy / height) * 0.5 - 0.72
        softness = 0.012 if shadow == "hard" else 0.12
        lighting = lighting * (1 - 0.48 / (1 + np.exp(-edge / softness)))
    scene *= (lighting * light)[:, :, None]
    scene *= np.array([0.94, 1.0, 1.03])  # Luz cálida de interior.
    if blur:
        scene = cv2.GaussianBlur(scene, (0, 0), blur * unit)
    scene += rng.normal(0, noise, scene.shape)
    image = np.clip(scene, 0, 255).astype(np.uint8)
    image = cv2.imdecode(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])[1], cv2.IMREAD_COLOR)
    return Photo(image, corners / (width, height), text, page)


# Nombre, tipo de página y ajustes de la foto. Los cuatro últimos son difíciles a propósito.
CASES: list[tuple[str, str, dict]] = [
    ("mesa de madera", "a4", {}),
    ("mesa oscura", "a4", {"background": "dark", "tilt": (-15, 10), "roll": -6}),
    ("tela", "letter", {"background": "cloth", "tilt": (20, 5), "roll": 8}),
    ("sombra suave", "a4", {"shadow": "soft", "tilt": (8, 12)}),
    ("sombra dura", "a4", {"shadow": "hard", "background": "dark"}),
    ("poca luz", "letter", {"light": 0.38, "noise": 7}),
    ("desenfoque", "a4", {"blur": 1.6}),
    ("muy inclinada", "a4", {"tilt": (32, -14), "fill": 0.68, "shift": (0, 0.05)}),
    ("hoja apaisada", "a4", {"roll": 93, "background": "cloth"}),
    ("girada 30 grados", "letter", {"roll": 30, "fill": 0.9}),
    ("dedo en un borde", "a4", {"finger": True}),
    ("recibo", "receipt", {"background": "wood", "tilt": (6, 6)}),
    ("tarjeta", "card", {"background": "wood", "size": (1600, 1200), "fill": 0.6}),
    ("tarjeta sobre tela", "card", {"background": "cloth", "size": (1600, 1200), "fill": 0.45, "roll": -10}),
    ("mármol", "a4", {"background": "marble"}),
    ("mesa blanca", "a4", {"background": "white", "tilt": (10, 4)}),
    ("mesa blanca con sombra", "letter", {"background": "white", "shadow": "soft"}),
    ("oscura y movida", "a4", {"light": 0.3, "noise": 9, "blur": 1.8, "background": "white"}),
]


def without_document(kind: str, seed: int = 0, size: tuple[int, int] = (1200, 1600)) -> np.ndarray:
    """Fotos en las que no hay que recortar nada."""
    rng = np.random.default_rng(seed)
    width, height = size
    if kind in {"wood", "cloth", "marble", "white", "dark"}:
        image = table(kind, width, height, rng)
    elif kind == "landscape":
        image = np.zeros((height, width, 3), np.float32)
        image[:] = np.linspace((235, 190, 140), (240, 225, 205), height)[:, None]
        for level, color in ((0.5, (120, 125, 110)), (0.62, (70, 110, 80)), (0.78, (45, 80, 60))):
            ridge = height * level + _noise(rng, width, 2, (170, 1))[0] * height * 0.05
            points = np.column_stack([np.arange(width), ridge])
            cv2.fillPoly(image, [np.vstack([points, [[width, height], [0, height]]]).astype(np.int32)], color)
        image += (_noise(rng, width, height, (6, 6)) * 8)[:, :, None]
    elif kind == "objects":
        image = table("wood", width, height, rng)
        for _ in range(7):
            center = tuple(int(value) for value in rng.uniform((0, 0), (width, height)))
            color = tuple(float(value) for value in rng.uniform(40, 230, 3))
            cv2.ellipse(image, center, tuple(int(value) for value in rng.uniform(80, 300, 2)), float(rng.uniform(0, 180)), 0, 360, color, -1, cv2.LINE_AA)
    elif kind in {"page", "page with box", "page with picture"}:
        # La hoja llena la foto: no se ve ningún borde, aunque haya recuadros dentro.
        page, _ = draw_page("a4", seed)
        if kind != "page":
            high, wide = page.shape[:2]
            area = page[int(high * 0.35):int(high * 0.62), int(wide * 0.2):int(wide * 0.8)]
            area[:] = (225, 215, 205) if kind == "page with box" else (90, 120, 100)
        image = cv2.resize(page[60:-60, 40:-40], size, interpolation=cv2.INTER_AREA).astype(np.float32)
        image *= (1 - 0.25 * np.linspace(0, 1, width))[None, :, None]
    else:
        raise ValueError(kind)
    image = image * 0.92 + rng.normal(0, 2.5, image.shape)
    return np.clip(image, 0, 255).astype(np.uint8)


EMPTY = ["wood", "cloth", "marble", "white", "dark", "landscape", "objects", "page", "page with box", "page with picture"]


def corner_error(found, photo: Photo) -> float:
    """Distancia media de las esquinas, como parte de la diagonal; no importa por cuál se empiece."""
    height, width = photo.image.shape[:2]
    scale = np.array([width, height])
    truth, found = photo.corners * scale, np.asarray(found) * scale
    return min(float(np.linalg.norm(np.roll(found, turn, axis=0) - truth, axis=1).mean()) for turn in range(4)) / math.hypot(width, height)
