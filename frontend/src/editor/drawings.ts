import type { PDFDocumentProxy } from "pdfjs-dist";
import type { PdfBounds } from "./types";

/** Lines and box edges of a page, in page points. The engine does not report them, so PDF.js does. */
type Matrix = readonly number[];
export type DrawingOps = Record<"save" | "restore" | "transform" | "paintFormXObjectBegin" | "paintFormXObjectEnd" | "constructPath" | "endPath" | "setFillRGBColor" | "setStrokeRGBColor" | "stroke" | "closeStroke" | "fill" | "eoFill", number>;

/** A map or a technical drawing has far more lines than any text can run into. */
const MAX_SEGMENTS = 20_000;

function multiply(a: Matrix, b: Matrix): Matrix {
  return [a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1], a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3], a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5]];
}

/** White lines cannot be seen on the page, so text may cross them. */
function isPaper(color: unknown) {
  if (typeof color !== "string" || !/^#[0-9a-f]{6}$/i.test(color)) return false;
  return [1, 3, 5].every((start) => parseInt(color.slice(start, start + 2), 16) > 234);
}

export function drawingSegments(list: { fnArray: ArrayLike<number>; argsArray: ArrayLike<unknown> }, ops: DrawingOps, base: Matrix): PdfBounds[] {
  const segments: PdfBounds[] = [];
  let state = { matrix: base, fill: "#000000" as unknown, stroke: "#000000" as unknown };
  const stack: Array<typeof state> = [];
  for (let index = 0; index < list.fnArray.length && segments.length < MAX_SEGMENTS; index += 1) {
    const operation = list.fnArray[index];
    const args = (list.argsArray[index] || []) as unknown[];
    if (operation === ops.save) stack.push(state);
    else if (operation === ops.restore || operation === ops.paintFormXObjectEnd) state = stack.pop() || state;
    else if (operation === ops.transform) state = { ...state, matrix: multiply(state.matrix, args as number[]) };
    else if (operation === ops.paintFormXObjectBegin) {
      stack.push(state);
      if (args[0]) state = { ...state, matrix: multiply(state.matrix, Array.from(args[0] as ArrayLike<number>)) };
    } else if (operation === ops.setFillRGBColor) state = { ...state, fill: args[0] };
    else if (operation === ops.setStrokeRGBColor) state = { ...state, stroke: args[0] };
    else if (operation === ops.constructPath) {
      const [paint, data] = args as [number, unknown[]];
      const path = data?.[0];
      // A path that is not painted only cuts what comes after it.
      if (paint === ops.endPath || !(path instanceof Float32Array)) continue;
      const filled = paint !== ops.stroke && paint !== ops.closeStroke;
      const stroked = paint !== ops.fill && paint !== ops.eoFill;
      if ((!filled || isPaper(state.fill)) && (!stroked || isPaper(state.stroke))) continue;
      addPath(path, state.matrix, segments);
    }
  }
  return segments;
}

function addPath(path: Float32Array, [a, b, c, d, e, f]: Matrix, segments: PdfBounds[]) {
  let start: [number, number] = [0, 0];
  let current = start;
  const point = (index: number): [number, number] => [a * path[index] + c * path[index + 1] + e, b * path[index] + d * path[index + 1] + f];
  const add = (...points: Array<[number, number]>) => {
    const xs = [current[0], ...points.map(([x]) => x)];
    const ys = [current[1], ...points.map(([, y]) => y)];
    const x = Math.min(...xs);
    const y = Math.min(...ys);
    segments.push({ x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y });
    current = points[points.length - 1];
  };
  for (let index = 0; index < path.length && segments.length < MAX_SEGMENTS;) {
    // The numbers are the DrawOPS of PDF.js: move, line, cubic curve, quadratic curve and close.
    switch (path[index++]) {
      case 0: start = current = point(index); index += 2; break;
      case 1: add(point(index)); index += 2; break;
      case 2: add(point(index), point(index + 2), point(index + 4)); index += 6; break;
      case 3: add(point(index), point(index + 2)); index += 4; break;
      case 4: if (current[0] !== start[0] || current[1] !== start[1]) add(start); break;
      default: return;
    }
  }
}

const known = new Map<string, PdfBounds[]>();
const pending = new Map<string, Promise<PdfBounds[]>>();
const keyOf = (path: string, pageIndex: number) => `${path}|${pageIndex}`;

/** Undefined while the page has not been read. */
export function knownDrawings(path: string, pageIndex: number) { return known.get(keyOf(path, pageIndex)); }

export function loadDrawings(path: string, pageIndex: number, document: PDFDocumentProxy | Promise<PDFDocumentProxy>): Promise<PdfBounds[]> {
  const key = keyOf(path, pageIndex);
  const ready = known.get(key);
  if (ready) return Promise.resolve(ready);
  let request = pending.get(key);
  if (!request) {
    request = (async () => {
      const [{ OPS, AnnotationMode }, pdf] = await Promise.all([import("pdfjs-dist"), document]);
      const page = await pdf.getPage(pageIndex + 1);
      const list = await page.getOperatorList({ annotationMode: AnnotationMode.DISABLE });
      return drawingSegments(list, OPS as unknown as DrawingOps, page.getViewport({ scale: 1, rotation: 0 }).transform);
    // Without the lines the text keeps the limits given by other texts and images.
    })().catch(() => [] as PdfBounds[]).then((segments) => {
      if (pending.get(key) === request) { known.set(key, segments); pending.delete(key); }
      return segments;
    });
    pending.set(key, request);
  }
  return request;
}

export function releaseDrawings() { known.clear(); pending.clear(); }
