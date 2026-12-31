"""Limpieza de la hoja ya enderezada: sombras, luz desigual, blanco del papel y blanco y negro."""

from __future__ import annotations

from dataclasses import dataclass

try:
    import numpy as np
except ImportError:  # pragma: no cover - la edición ligera no lo incluye; se explica al usar la herramienta
    np = None


_WORK = 640


@dataclass(frozen=True)
class Paper:
    light: np.ndarray  # Color del papel iluminado en cada punto, a escala reducida.
    colour: float  # Distancia del papel al gris; alta en tarjetas y formularios de color.
    share: float  # Parte de la hoja que es papel y no fotos ni fondos de color.


def read_paper(image: np.ndarray) -> Paper:
    """Calcula cómo está iluminado el papel sin confundir sus sombras con fotos o recuadros impresos."""
    import cv2

    scale = min(1.0, _WORK / max(image.shape[:2]))
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
    height, width = small.shape[:2]
    size = max(5, max(height, width) // 32) | 1
    closed = cv2.medianBlur(cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))), 5)
    grey = cv2.cvtColor(closed, cv2.COLOR_BGR2GRAY).astype(np.float32)
    surface = _surface(grey)
    ratio = grey / surface
    lab = cv2.cvtColor(closed, cv2.COLOR_BGR2LAB).astype(np.float32)[:, :, 1:] - 128
    # En la oscuridad el mismo tinte mide menos: se compara como si toda la hoja tuviera la misma luz.
    tint = lab / np.maximum(grey / max(float(np.percentile(grey, 95)), 1), 0.25)[:, :, None]
    lit = ratio > 0.9
    usual = np.median(tint[lit], axis=0) if lit.any() else np.zeros(2)
    coloured = np.linalg.norm(tint - usual, axis=2) > 15
    dim = ratio < 0.86
    other = coloured | (ratio < 0.3)
    count, labels, stats, _ = cv2.connectedComponentsWithStats((dim & ~other).astype(np.uint8))
    for index in range(1, count):
        x, y, wide, tall, area = stats[index]
        touches = x <= 2 or y <= 2 or x + wide >= width - 2 or y + tall >= height - 2
        # Una sombra entra desde fuera de la hoja; un recuadro gris queda dentro de ella.
        if not touches and area > 30:
            other |= labels == index
    mask = cv2.dilate(other.astype(np.uint8), np.ones((7, 7), np.uint8))
    share = 1.0 - float(other.mean())
    if 0.005 < float(mask.mean()) < 0.97:
        closed = cv2.inpaint(closed, mask, 5, cv2.INPAINT_TELEA)
    light = cv2.GaussianBlur(closed, (0, 0), 1.6).astype(np.float32)
    return Paper(np.maximum(light, 6), float(np.linalg.norm(usual)), share)


def _surface(grey: np.ndarray) -> np.ndarray:
    """Superficie suave ajustada a lo más claro de la hoja."""
    height, width = grey.shape
    y, x = np.mgrid[-1:1:height * 1j, -1:1:width * 1j]
    terms = np.stack([np.ones_like(x), x, y, x * y, x**2, y**2], axis=-1)
    step = max(1, min(height, width) // 60)
    basis, values = terms[::step, ::step].reshape(-1, 6), grey[::step, ::step].ravel()
    keep = values >= np.percentile(values, 40)
    weights = np.zeros(6)
    for _ in range(5):
        weights = np.linalg.lstsq(basis[keep], values[keep], rcond=None)[0]
        fitted = basis @ weights
        updated = values > fitted * 0.9
        if updated.sum() < 30:
            break
        keep = updated
    return np.clip(terms @ weights, max(6.0, float(np.percentile(grey, 60)) * 0.5), 255).astype(np.float32)


def clean_colour(image: np.ndarray, paper: Paper, keep_tint: bool = False) -> np.ndarray:
    """Papel blanco y uniforme, con los colores de lo impreso. Devuelve gris si la hoja no tiene color."""
    import cv2

    height, width = image.shape[:2]
    light = paper.light
    tinted = keep_tint or paper.colour > 22
    if tinted:
        level = light.max(axis=2, keepdims=True)
        light = np.repeat(level, 3, axis=2)
    light = cv2.resize(light, (width, height), interpolation=cv2.INTER_LINEAR)
    result = cv2.divide(image.astype(np.float32), light)
    # Lo casi blanco pasa a blanco y la tinta recupera fuerza, sin saltos que borren trazos suaves.
    result = np.clip(result * 0.97 if tinted else (result - 0.06) / 0.87, 0, 1)
    result = (result ** 1.15 * 255).astype(np.uint8)
    grain = _grain(result)
    if grain > 5:
        # Con poca luz el grano ensucia el papel y multiplica el peso del archivo.
        result = cv2.bilateralFilter(result, 5, min(60.0, grain * 4), 2)
    soft = cv2.GaussianBlur(result, (0, 0), 1.2)
    result = cv2.addWeighted(result, 1.55, soft, -0.55, 0)
    if not has_colour(result):
        return cv2.cvtColor(result, cv2.COLOR_BGR2GRAY)
    return result


def clean_rim(image: np.ndarray) -> None:
    """Quita el hilo de mesa que queda en el canto, solo donde justo al lado hay papel en blanco."""
    rim = max(2, round(max(image.shape[:2]) / 400))
    for view in (image, image[::-1], image.swapaxes(0, 1), image[:, ::-1].swapaxes(0, 1)):
        beside = view[rim:rim * 3]
        blank = beside.min(axis=0) > 225
        if blank.ndim == 2:
            blank = blank.all(axis=1)
        view[:rim, blank] = 255


def has_colour(image: np.ndarray) -> bool:
    import cv2

    small = cv2.resize(image, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA) if min(image.shape[:2]) > 200 else image
    spread = small.max(axis=2).astype(np.int16) - small.min(axis=2)
    return float((spread > 40).mean()) > 0.0015


def _grain(image: np.ndarray) -> float:
    """Fuerza del grano en las zonas lisas."""
    import cv2

    grey = (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image)[::2, ::2].astype(np.float32)
    detail = abs(grey - cv2.blur(grey, (5, 5)))
    return float(np.median(detail[grey < 254])) * 1.48 if (grey < 254).mean() > 0.3 else 0.0


def clean_ink(image: np.ndarray, paper: Paper) -> np.ndarray:
    """Imagen de dos tonos: 0 tinta, 255 papel."""
    import cv2

    height, width = image.shape[:2]
    light = cv2.resize(cv2.cvtColor(paper.light.astype(np.uint8), cv2.COLOR_BGR2GRAY), (width, height), interpolation=cv2.INTER_LINEAR)
    grey = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (0, 0), 0.8)
    even = np.clip(cv2.divide(grey.astype(np.float32), np.maximum(light, 6).astype(np.float32)) * 235, 0, 255).astype(np.uint8)
    grain = _grain(even)
    if grain > 3:
        even = cv2.GaussianBlur(even, (0, 0), 1.3)
    block = max(15, round(max(height, width) / 60)) | 1
    around = cv2.GaussianBlur(even, (block, block), 0).astype(np.int16)
    # Cada punto se compara con lo que tiene alrededor. Sobre un fondo oscuro, lo claro son las letras.
    margin = float(np.clip(_grain(even) * 3.5, 11, 24))
    local = np.where(around > 150, even > around - margin, even > around + 14).astype(np.uint8) * 255
    ink = cv2.bitwise_not(local)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    speck = max(3, round((max(height, width) / 1100) ** 2 * (1.5 if grain <= 3 else 4)))
    left, top, wide, tall = (stats[:, index] for index in range(4))
    sliver = max(3, max(height, width) // 250)
    # Restos de la mesa pegados al canto de la hoja.
    rim = ((wide <= sliver) & ((left == 0) | (left + wide == width))) | ((tall <= sliver) & ((top == 0) | (top + tall == height)))
    small = (stats[:, cv2.CC_STAT_AREA] < speck) | rim
    small[0] = False
    local[small[labels]] = 255
    return local


def skew_angle(image: np.ndarray) -> float:
    """Inclinación de los renglones en grados, o 0 si no está clara. Solo para fotos usadas enteras."""
    import cv2

    scale = min(1.0, 900 / max(image.shape[:2]))
    grey = cv2.cvtColor(cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    marks = cv2.morphologyEx(grey, cv2.MORPH_BLACKHAT, np.ones((11, 11), np.uint8))
    ink = (marks > max(18, 4 * float(np.median(marks)))).astype(np.float32)
    height, width = ink.shape
    if ink.sum() < 400:
        return 0.0

    def sharpness(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1)
        turned = cv2.warpAffine(ink, matrix, (width, height))[int(height * 0.1):int(height * 0.9), int(width * 0.1):int(width * 0.9)]
        # Los renglones pueden ir a lo ancho o a lo alto, si la foto está de lado.
        return max(float(np.square(np.diff(turned.sum(axis=axis))).sum()) for axis in (0, 1))

    angles = np.arange(-9, 9.01, 0.75)
    scores = np.array([sharpness(angle) for angle in angles])
    best = float(angles[scores.argmax()])
    if scores.max() < 2.0 * float(np.median(scores)) or abs(best) >= 9:
        return 0.0
    fine = np.arange(best - 0.6, best + 0.61, 0.15)
    best = float(fine[np.argmax([sharpness(angle) for angle in fine])])
    return best if abs(best) >= 0.3 else 0.0
