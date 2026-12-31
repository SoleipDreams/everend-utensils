import type { PdfBounds, PdfEditorObject, PdfPageDescriptor } from "./types";

export type Point = [number, number];

export function unionBounds(bounds: PdfBounds[]): PdfBounds {
  const x = Math.min(...bounds.map((item) => item.x));
  const y = Math.min(...bounds.map((item) => item.y));
  const right = Math.max(...bounds.map((item) => item.x + item.width));
  const bottom = Math.max(...bounds.map((item) => item.y + item.height));
  return { x, y, width: right - x, height: bottom - y };
}

export function boundsFromPoints(points: Point[]): PdfBounds {
  const box = unionBounds(points.map(([x, y]) => ({ x, y, width: 0, height: 0 })));
  return { ...box, width: Math.max(1, box.width), height: Math.max(1, box.height) };
}

export function growBounds(bounds: PdfBounds, margin: number): PdfBounds {
  return { x: bounds.x - margin, y: bounds.y - margin, width: bounds.width + 2 * margin, height: bounds.height + 2 * margin };
}

export function intersects(a: PdfBounds, b: PdfBounds): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

/** Turn a displacement on screen into page coordinates. Pages are drawn unrotated and then turned with CSS. */
export function screenToPageDelta(dx: number, dy: number, rotation: number, zoom: number): Point {
  const x = dx / zoom;
  const y = dy / zoom;
  switch (((rotation % 360) + 360) % 360) {
    case 90: return [y, -x];
    case 180: return [-x, -y];
    case 270: return [-y, x];
    default: return [x, y];
  }
}

/** Page point below the cursor; `rect` is the turned page as reported by getBoundingClientRect. */
export function screenToPagePoint(clientX: number, clientY: number, rect: DOMRect, page: PdfPageDescriptor, zoom: number): Point {
  const [dx, dy] = screenToPageDelta(clientX - rect.left - rect.width / 2, clientY - rect.top - rect.height / 2, page.rotation, zoom);
  return [
    Math.max(0, Math.min(page.width, page.width / 2 + dx)),
    Math.max(0, Math.min(page.height, page.height / 2 + dy)),
  ];
}

export function displaySize(page: PdfPageDescriptor) {
  return page.rotation % 180 ? { width: page.height, height: page.width } : { width: page.width, height: page.height };
}

/** Coordinates stored in an object at creation follow the box when it is moved or resized. */
export function mapFromOriginal(item: PdfEditorObject, bounds: PdfBounds) {
  const original = (item.payload.original_bounds as PdfBounds | undefined) || item.bounds;
  const scaleX = bounds.width / original.width;
  const scaleY = bounds.height / original.height;
  return {
    point: ([x, y]: Point): Point => [(x - original.x) * scaleX, (y - original.y) * scaleY],
    rect: (rect: PdfBounds): PdfBounds => ({ x: (rect.x - original.x) * scaleX, y: (rect.y - original.y) * scaleY, width: rect.width * scaleX, height: rect.height * scaleY }),
  };
}

export function sameBounds(a: PdfBounds, b: PdfBounds): boolean {
  return (["x", "y", "width", "height"] as const).every((key) => Math.abs(a[key] - b[key]) <= 0.75);
}
