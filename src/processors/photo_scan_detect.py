"""Busca las cuatro esquinas de una hoja, tarjeta o recibo en una foto."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Optional

try:
    import numpy as np
except ImportError:  # pragma: no cover - la edición ligera no lo incluye; se explica al usar la herramienta
    np = None


_WORK = 800  # Lado mayor de la copia en la que se buscan los bordes.
_FINE = 2400  # Copia en la que después se afinan.
_SAMPLES = 48
# Con menos seguridad no se recorta: la foto completa siempre es mejor que perder una parte.
CROP_CONFIDENCE = 0.75
SURE_CONFIDENCE = 0.88

FULL_PHOTO = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


def _cross(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    """Producto vectorial de vectores del plano: numpy dejará de admitirlos en ``np.cross``."""
    return first[..., 0] * second[..., 1] - first[..., 1] * second[..., 0]


@dataclass(frozen=True)
class Sheet:
    """Esquinas en fracciones de la foto: arriba izquierda, arriba derecha, abajo derecha y abajo izquierda."""

    corners: tuple[tuple[float, float], ...]
    confidence: float
    found: bool


def find_sheet(image: np.ndarray) -> Sheet:
    """``image`` es BGR de 8 bits. Si no hay cuatro bordes claros, devuelve la foto completa."""
    import cv2

    height, width = image.shape[:2]
    scale = min(1.0, _WORK / max(height, width))
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
    if min(small.shape[:2]) < 60:
        return Sheet(FULL_PHOTO, 0.0, False)
    # Una foto oscura se aclara antes de buscar: los bordes se miden igual con poca luz.
    bright = float(np.percentile(small.max(axis=2), 98))
    lit = cv2.convertScaleAbs(small, alpha=min(4.0, 235 / max(bright, 1))) if bright < 200 else small
    planes = _planes(lit)
    best: Optional[tuple[float, np.ndarray]] = None
    quads = _candidates(lit, planes)
    if len(quads):
        best = _choose(quads, planes)
    if best is None or best[0] < 0.2:
        return Sheet(FULL_PHOTO, round(best[0], 3) if best else 0.0, False)
    confidence, quad = best
    if confidence >= CROP_CONFIDENCE and _text_outside(image, quad / scale):
        # Lo encontrado es un recuadro o una imagen dentro de una hoja que llena la foto.
        confidence = min(confidence, CROP_CONFIDENCE - 0.15)
    if confidence < CROP_CONFIDENCE:
        return Sheet(FULL_PHOTO, round(confidence, 3), False)
    quad = _refine(image, quad / (small.shape[1], small.shape[0]))
    return Sheet(tuple((round(float(x), 5), round(float(y), 5)) for x, y in quad), round(confidence, 3), True)


def _planes(small: np.ndarray) -> np.ndarray:
    """Luz y color sin letras ni grano, para que los bordes que queden sean de objetos."""
    import cv2

    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    size = max(5, round(max(small.shape[:2]) / 90)) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    light = cv2.medianBlur(cv2.morphologyEx(lab[:, :, 0], cv2.MORPH_CLOSE, kernel), 5)
    # El color pesa más: una hoja blanca sobre una mesa clara a menudo solo se distingue por él.
    colours = [np.clip((cv2.medianBlur(lab[:, :, channel], 5).astype(np.float32) - 128) * 1.6 + 128, 0, 255) for channel in (1, 2)]
    return np.dstack([light.astype(np.float32), *colours])


def _gradient(planes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    import cv2

    smooth = cv2.GaussianBlur(planes, (0, 0), 1.2)
    return cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3) / 4, cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3) / 4


def _candidates(small: np.ndarray, planes: np.ndarray) -> np.ndarray:
    """Cuadriláteros posibles: combinaciones de rectas largas y contornos de zonas."""
    import cv2

    height, width = small.shape[:2]
    diagonal = math.hypot(width, height)
    segments = []
    detector = cv2.createLineSegmentDetector()
    layers = [cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), planes[:, :, 0].astype(np.uint8), planes[:, :, 1].astype(np.uint8), planes[:, :, 2].astype(np.uint8)]
    for layer in layers:
        found = detector.detect(layer)[0]
        if found is not None:
            segments.append(found.reshape(-1, 4))
    quads: list[np.ndarray] = []
    if segments:
        lines = np.concatenate(segments)
        lengths = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1])
        lines, lengths = lines[lengths > diagonal * 0.025], lengths[lengths > diagonal * 0.025]
        for turned in (0.0, 45.0):
            quads.extend(_line_quads(lines, lengths, turned, width, height))
    quads.extend(_region_quads(planes, width, height))
    if not quads:
        return np.empty((0, 4, 2), np.float32)
    return np.stack(quads).astype(np.float32)


def _line_quads(lines: np.ndarray, lengths: np.ndarray, turned: float, width: int, height: int) -> list[np.ndarray]:
    if not len(lines):
        return []
    angles = np.degrees(np.arctan2(lines[:, 3] - lines[:, 1], lines[:, 2] - lines[:, 0]))
    relative = (angles - turned + 45) % 180
    groups = []
    for selected in (relative < 90, relative >= 90):
        groups.append(_strong_lines(lines[selected], lengths[selected], math.hypot(width, height)))
    first, second = groups
    if len(first) < 2 or len(second) < 2:
        return []
    pairs_a, pairs_b = np.array(list(combinations(range(len(first)), 2))), np.array(list(combinations(range(len(second)), 2)))
    # Los cuatro cruces de cada par de rectas con cada par de la otra dirección.
    crosses = np.cross(first[:, None, :], second[None, :, :])
    with np.errstate(divide="ignore", invalid="ignore"):
        points = crosses[:, :, :2] / crosses[:, :, 2:]
    a, b = np.repeat(pairs_a, len(pairs_b), axis=0), np.tile(pairs_b, (len(pairs_a), 1))
    quads = np.stack([points[a[:, 0], b[:, 0]], points[a[:, 0], b[:, 1]], points[a[:, 1], b[:, 1]], points[a[:, 1], b[:, 0]]], axis=1)
    return list(quads[_plausible(quads, width, height)])


def _strong_lines(lines: np.ndarray, lengths: np.ndarray, diagonal: float, limit: int = 14) -> np.ndarray:
    """Junta los tramos de una misma recta y devuelve las más largas como (a, b, c)."""
    remaining = np.argsort(-lengths)
    chosen: list[tuple[float, np.ndarray]] = []
    middle = (lines[:, :2] + lines[:, 2:]) / 2
    used = np.zeros(len(lines), bool)
    for index in remaining:
        if used[index]:
            continue
        direction = (lines[index, 2:] - lines[index, :2]) / lengths[index]
        normal = np.array([-direction[1], direction[0]])
        offsets = np.maximum(abs((lines[:, :2] - middle[index]) @ normal), abs((lines[:, 2:] - middle[index]) @ normal))
        near = (offsets < diagonal * 0.006) & ~used
        points = np.concatenate([lines[near, :2], lines[near, 2:]])
        weights = np.concatenate([lengths[near], lengths[near]])
        center = np.average(points, axis=0, weights=weights)
        spread = (points - center) * weights[:, None]
        _, vectors = np.linalg.eigh(spread.T @ (points - center))
        normal = vectors[:, 0]
        used |= near
        chosen.append((float(lengths[near].sum()), np.array([normal[0], normal[1], -normal @ center])))
    chosen.sort(key=lambda item: -item[0])
    return np.array([line for _, line in chosen[:limit]]) if chosen else np.empty((0, 3))


def _region_quads(planes: np.ndarray, width: int, height: int) -> list[np.ndarray]:
    import cv2

    quads = []
    light = planes[:, :, 0].astype(np.uint8)
    otsu, _ = cv2.threshold(light, 0, 255, cv2.THRESH_OTSU)
    masks = [cv2.threshold(light, level, 255, cv2.THRESH_BINARY)[1] for level in {int(otsu), int(otsu * 0.85), int(min(250, otsu * 1.15))}]
    for channel in (1, 2):
        masks.append(cv2.threshold(planes[:, :, channel].astype(np.uint8), 0, 255, cv2.THRESH_OTSU)[1])
    kernel = np.ones((5, 5), np.uint8)
    for mask in [*masks, *(cv2.bitwise_not(mask) for mask in masks)]:
        opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        for contour in cv2.findContours(opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            if cv2.contourArea(contour) < width * height * 0.03:
                continue
            hull = cv2.convexHull(contour)
            around = cv2.arcLength(hull, True)
            for precision in (0.02, 0.04, 0.07):
                shape = cv2.approxPolyDP(hull, precision * around, True)
                if len(shape) == 4:
                    quads.append(shape.reshape(4, 2).astype(np.float32))
                    break
    if not quads:
        return []
    stacked = np.stack(quads)
    return list(stacked[_plausible(stacked, width, height)])


def _plausible(quads: np.ndarray, width: int, height: int) -> np.ndarray:
    """Convexo, de tamaño razonable, sin ángulos imposibles y con las esquinas dentro de la foto, o casi."""
    margin = 0.04 * max(width, height)
    finite = np.isfinite(quads).all(axis=(1, 2))
    quads = np.where(finite[:, None, None], quads, 0)
    inside = ((quads >= -margin) & (quads <= np.array([width, height]) + margin)).all(axis=(1, 2))
    sides = np.roll(quads, -1, axis=1) - quads
    lengths = np.linalg.norm(sides, axis=2) + 1e-6
    turns = _cross(sides, np.roll(sides, -1, axis=1))
    convex = (turns > 0).all(axis=1) | (turns < 0).all(axis=1)
    sines = abs(turns) / (lengths * np.roll(lengths, -1, axis=1))
    area = abs(_cross(quads[:, 2] - quads[:, 0], quads[:, 3] - quads[:, 1])) / 2
    opposite = np.minimum(lengths[:, 0], lengths[:, 2]) / np.maximum(lengths[:, 0], lengths[:, 2])
    other = np.minimum(lengths[:, 1], lengths[:, 3]) / np.maximum(lengths[:, 1], lengths[:, 3])
    return (
        finite & inside & convex & (sines.min(axis=1) > 0.7) & (area > width * height * 0.04)
        & (np.minimum(opposite, other) > 0.45) & (lengths.min(axis=1) > 0.09 * max(width, height))
    )


def _look(image: np.ndarray, points: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    x = np.clip(np.rint(points[..., 0]).astype(np.int32), 0, width - 1)
    y = np.clip(np.rint(points[..., 1]).astype(np.int32), 0, height - 1)
    return image[y, x]


def _choose(quads: np.ndarray, planes: np.ndarray) -> Optional[tuple[float, np.ndarray]]:
    import cv2

    height, width = planes.shape[:2]
    quads = np.stack([_ordered(quad) for quad in quads]) if len(quads) < 60 else _ordered_many(quads)
    gx, gy = _gradient(planes)
    strength = np.sqrt(gx**2 + gy**2).max(axis=2)
    # El umbral crece con el grano de la mesa, así una veta no cuenta como borde.
    threshold = float(np.clip(np.median(strength) * 3.0, 2.2, 14))
    steps = (np.arange(_SAMPLES) + 0.5) / _SAMPLES
    reach = cv2.dilate(strength, np.ones((5, 5), np.uint8))

    def along(chosen: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        starts, sides = chosen, np.roll(chosen, -1, axis=1) - chosen
        points = starts[:, :, None] + sides[:, :, None] * steps[None, None, :, None]
        lengths = np.linalg.norm(sides, axis=2, keepdims=True) + 1e-6
        # Girando en el sentido del reloj, la normal que apunta hacia dentro.
        normals = np.stack([-sides[:, :, 1], sides[:, :, 0]], axis=2) / lengths
        return points, normals

    points, _ = along(quads)
    rough = (_look(reach, points) > threshold).mean(axis=2)
    area = abs(_cross(quads[:, 2] - quads[:, 0], quads[:, 3] - quads[:, 1])) / 2 / (width * height)
    first = rough.min(axis=1) * 0.5 + rough.mean(axis=1) * 0.5 + 0.15 * np.sqrt(np.minimum(area, 1))
    keep = np.argsort(-first)[:400]
    quads, area = quads[keep], area[keep]

    points, normals = along(quads)
    outward = normals[:, :, None]
    crossing = np.zeros(points.shape[:3], np.float32)
    for shift in range(-3, 4):
        place = points + outward * shift
        change = abs(_look(gx, place) * outward[..., 0:1] + _look(gy, place) * outward[..., 1:2]).max(axis=3)
        crossing = np.maximum(crossing, change)
    edge = (crossing > threshold).mean(axis=2)

    # A un lado del borde hay papel y al otro no: una línea impresa en la hoja no cumple esto.
    inner = np.mean([_look(planes, points + outward * shift) for shift in (6, 9, 12)], axis=0)
    outer = np.mean([_look(planes, points - outward * shift) for shift in (6, 9, 12)], axis=0)
    gap = np.linalg.norm(inner - outer, axis=3)
    middle = np.median(gap, axis=2)
    # Un lado mucho menos marcado que los otros suele ser una veta o una junta de la mesa.
    differs = np.clip((middle - 2.0) / 10.0, 0, 1) * np.clip(middle / (0.3 * middle.max(axis=1, keepdims=True) + 1e-6), 0, 1)
    separated = (gap > max(3.5, threshold * 0.8)).mean(axis=2)
    border = _beyond(points, width, height)
    support = np.where(border, 0.55, edge * (0.2 + 0.4 * separated + 0.4 * differs))

    score = (0.55 * support.min(axis=1) + 0.45 * support.mean(axis=1)) * np.clip(1.3 - 2.0 * _skewness(quads, width, height), 0.3, 1)
    even = middle.min(axis=1) / (middle.max(axis=1) + 1e-6)
    ranked = score + 0.12 * np.sqrt(np.minimum(area, 1)) + 0.25 * np.minimum(even, 0.6)
    ranked[border.sum(axis=1) > 1] -= 1
    winner = int(np.argmax(ranked))
    if ranked[winner] <= 0:
        return None
    # Una franja de color en la hoja también parece un borde: si algo mayor lo contiene y es casi igual de claro, gana lo mayor.
    margin = 0.012 * max(width, height)
    for index in np.argsort(-area):
        if area[index] <= area[winner] * 1.04:
            break
        if score[index] < max(0.55, score[winner] * 0.93) or support[index].min() < support[winner].min() * 0.9 or even[index] < min(0.25, even[winner] * 0.6) or border[index].any():
            continue
        if all(cv2.pointPolygonTest(quads[index].astype(np.float32), tuple(map(float, corner)), True) > -margin for corner in quads[winner]):
            winner = int(index)
            break
    return float(np.clip(score[winner] * 1.12, 0, 1)), quads[winner]


def _skewness(quads: np.ndarray, width: int, height: int) -> np.ndarray:
    """Cuánto se aparta de un rectángulo visto con un objetivo normal: 0 es posible, 1 no lo es en absoluto."""
    result = np.ones(len(quads))
    for focal in (0.65, 0.8, 1.1, 2.0):
        first, second = plane_axes(quads, width, height, focal * max(width, height))
        cosine = abs((first * second).sum(axis=1)) / (np.linalg.norm(first, axis=1) * np.linalg.norm(second, axis=1) + 1e-9)
        result = np.minimum(result, cosine)
    return result


def plane_axes(quads: np.ndarray, width: float, height: float, focal: float) -> tuple[np.ndarray, np.ndarray]:
    """Direcciones en el espacio del ancho y del alto de cada hoja; sus largos dan la proporción."""
    points = np.concatenate([(quads - np.array([width, height]) / 2) / focal, np.ones((*quads.shape[:2], 1))], axis=2).astype(np.float64)
    m1, m2, m3, m4 = points[:, 0], points[:, 1], points[:, 3], points[:, 2]
    k2 = (np.cross(m1, m4) * m3).sum(axis=1) / ((np.cross(m2, m4) * m3).sum(axis=1) + 1e-12)
    k3 = (np.cross(m1, m4) * m2).sum(axis=1) / ((np.cross(m3, m4) * m2).sum(axis=1) + 1e-12)
    return k2[:, None] * m2 - m1, k3[:, None] * m3 - m1


def _beyond(points: np.ndarray, width: int, height: int) -> np.ndarray:
    """Lados que coinciden con el final de la foto: ahí no hay borde que ver."""
    x, y = points[..., 0], points[..., 1]
    outside = (x < 4) | (y < 4) | (x > width - 5) | (y > height - 5)
    return outside.mean(axis=2) > 0.6


def _ordered(quad: np.ndarray) -> np.ndarray:
    return _ordered_many(quad[None])[0]


def _ordered_many(quads: np.ndarray) -> np.ndarray:
    """Sentido del reloj, empezando por la esquina más cercana a la de arriba a la izquierda."""
    center = quads.mean(axis=1, keepdims=True)
    angles = np.arctan2(quads[..., 1] - center[..., 1], quads[..., 0] - center[..., 0])
    order = np.argsort(angles, axis=1)
    quads = np.take_along_axis(quads, order[..., None], axis=1)
    first = np.argmin(quads.sum(axis=2), axis=1)
    index = (np.arange(4)[None] + first[:, None]) % 4
    return np.take_along_axis(quads, index[..., None], axis=1)


def order_corners(corners: Any) -> np.ndarray:
    return _ordered(np.asarray(corners, np.float32))


def _text_outside(image: np.ndarray, quad: np.ndarray) -> bool:
    """Indica si alrededor de lo encontrado sigue habiendo renglones de texto."""
    return text_lines(image, quad) >= 5


def text_lines(image: np.ndarray, skipped: Optional[np.ndarray] = None) -> int:
    """Cuenta renglones de texto en la foto; con ``skipped``, solo los de fuera de esa zona y sobre papel igual de claro."""
    import cv2

    scale = min(1.0, 1600 / max(image.shape[:2]))
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    grey = cv2.GaussianBlur(cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else grey, (3, 3), 0)
    marks = cv2.morphologyEx(grey, cv2.MORPH_BLACKHAT, np.ones((15, 15), np.uint8))
    searched = np.full(grey.shape, 255, np.uint8)
    if skipped is not None:
        area = (skipped * scale).astype(np.int32)
        cv2.fillConvexPoly(searched, area, 0)
        searched = cv2.erode(searched, np.ones((25, 25), np.uint8))
        within = np.zeros(grey.shape, np.uint8)
        cv2.fillConvexPoly(within, area, 1)
        paper = cv2.dilate(grey, np.ones((9, 9), np.uint8))
        searched[paper < 0.7 * float(np.median(paper[within > 0]))] = 0
    if not searched.any():
        return 0
    # Con poca luz el grano también deja puntos: la tinta tiene que destacar sobre él.
    level = max(10.0, 0.16 * float(np.percentile(grey, 90)), 3.0 * float(np.median(marks[searched > 0])))
    ink = cv2.bitwise_and((marks > level).astype(np.uint8) * 255, searched)
    lines = 0
    for turned in (ink, ink.T.copy()):
        joined = cv2.morphologyEx(turned, cv2.MORPH_CLOSE, np.ones((1, 17), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(joined)
        for x, y, wide, tall, _area in stats[1:count]:
            if not (5 <= tall <= 45 and wide >= 60 and wide > 3 * tall):
                continue
            # Un renglón alterna letras y huecos; una veta de madera es continua.
            filled = turned[y:y + tall, x:x + wide].any(axis=0)
            gaps = int((np.diff(filled.astype(np.int8)) == -1).sum())
            lines += gaps * tall * 2.2 > wide and gaps >= 5
    return lines


def _refine(image: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Ajusta cada lado al cambio de luz más fuerte en una copia más grande y recalcula los cruces."""
    import cv2

    height, width = image.shape[:2]
    scale = min(1.0, _FINE / max(height, width))
    fine = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
    height, width = fine.shape[:2]
    corners = quad * (width, height)
    lab = cv2.GaussianBlur(cv2.cvtColor(fine, cv2.COLOR_BGR2LAB), (5, 5), 0).astype(np.float32)
    lab[:, :, 1:] *= 1.6
    reach = max(6, round(max(width, height) / 110))
    lines = []
    for index in range(4):
        start, end = corners[index], corners[(index + 1) % 4]
        side = end - start
        normal = np.array([-side[1], side[0]]) / (np.linalg.norm(side) + 1e-6)
        fallback = np.array([normal[0], normal[1], -normal @ start])
        if _beyond((start + side * np.linspace(0.05, 0.95, 20)[:, None])[None, None], width, height)[0, 0]:
            lines.append(fallback)
            continue
        steps = np.linspace(0.04, 0.96, 160)
        shifts = np.arange(-reach, reach + 1)
        points = start + side * steps[:, None, None] + normal * shifts[None, :, None]
        profile = _look(lab, points)
        change = np.linalg.norm(profile[:, 4:] - profile[:, :-4], axis=2)
        change *= np.exp(-((shifts[2:-2] / (reach * 0.7)) ** 2) / 2)
        peak = change.argmax(axis=1)
        strong = change.max(axis=1) > max(4.0, float(np.median(change)) * 2)
        if strong.sum() < 30:
            lines.append(fallback)
            continue
        chosen = points[np.arange(len(steps)), peak + 2][strong].astype(np.float32)
        line = fallback
        for _ in range(3):
            vx, vy, x0, y0 = cv2.fitLine(chosen, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
            line = np.array([-vy, vx, vy * x0 - vx * y0])
            away = abs(chosen @ line[:2] + line[2])
            near = away < max(1.5, 2.0 * float(np.median(away)))
            if near.all() or near.sum() < 25:
                break
            chosen = chosen[near]
        lines.append(line)
    refined = []
    for index in range(4):
        cross = np.cross(lines[index - 1], lines[index])
        point = cross[:2] / cross[2] if abs(cross[2]) > 1e-9 else corners[index]
        refined.append(point if np.linalg.norm(point - corners[index]) < reach * 2.5 else corners[index])
    return np.clip(np.array(refined) / (width, height), 0, 1)
