import type { Corner } from "./PageSurface";
import { fitOf, withFit } from "./imageEdits";
import { paragraphIdOf } from "./textEdits";
import { unionBounds, type Point } from "./geometry";
import type { PdfAnnotation, PdfBounds, PdfEditorObject, PdfPageDescriptor } from "./types";

const MIN_SIZE = 8;
/** A hand moves a little during a click, so shorter movements are not a drag. */
export const DRAG_THRESHOLD = 3;

function turn(x: number, y: number, degrees: number): Point {
  const angle = degrees * Math.PI / 180;
  return [x * Math.cos(angle) - y * Math.sin(angle), x * Math.sin(angle) + y * Math.cos(angle)];
}

/** Resize from a handle. The opposite side stays in place, also when the object is turned. */
export function resizeBounds(bounds: PdfBounds, handle: Corner, dx: number, dy: number, free: boolean, rotation = 0): PdfBounds {
  const [x, y] = rotation ? turn(dx, dy, -rotation) : [dx, dy];
  const horizontal = handle.includes("e") ? 1 : handle.includes("w") ? -1 : 0;
  const vertical = handle.includes("s") ? 1 : handle.includes("n") ? -1 : 0;
  let width = Math.max(Math.min(MIN_SIZE, bounds.width), bounds.width + horizontal * x);
  let height = Math.max(Math.min(MIN_SIZE, bounds.height), bounds.height + vertical * y);
  if (horizontal && vertical && !free) {
    // The pointer is projected on the diagonal, so the box follows it without jumping between axes.
    const change = (horizontal * x * bounds.width + vertical * y * bounds.height) / (bounds.width ** 2 + bounds.height ** 2);
    const factor = Math.max(Math.min(1, MIN_SIZE / Math.max(bounds.width, bounds.height)), 1 + change);
    width = bounds.width * factor;
    height = bounds.height * factor;
  }
  const [shiftX, shiftY] = turn(horizontal * (width - bounds.width) / 2, vertical * (height - bounds.height) / 2, rotation);
  return { x: bounds.x + (bounds.width - width) / 2 + shiftX, y: bounds.y + (bounds.height - height) / 2 + shiftY, width, height };
}

/** An image that was stretched on purpose must fill its box instead of being centered in it. */
export function boundsChanges(object: PdfEditorObject, bounds: PdfBounds): Partial<PdfEditorObject> {
  const before = object.bounds.width / object.bounds.height;
  const stretched = Math.abs(bounds.width / bounds.height / before - 1) > 0.005;
  if (!stretched || !object.payload.path || fitOf(object.payload) !== "fit") return { bounds };
  return { bounds, payload: withFit(object.payload, "stretch") };
}

/** Same width with the height that belongs to it, or smaller if it would leave the page. */
export function restoreRatio(bounds: PdfBounds, ratio: number, page: { width: number; height: number }): PdfBounds {
  const width = Math.min(bounds.width, page.width, page.height * ratio);
  const height = width / ratio;
  return { x: bounds.x, y: Math.max(0, Math.min(bounds.y, page.height - height)), width, height };
}

export type Target = { kind: "object" | "paragraph" | "image" | "annotation"; id: string; bounds: PdfBounds; annotation?: PdfAnnotation };

function contains(bounds: PdfBounds, [x, y]: Point, rotation = 0) {
  const centerX = bounds.x + bounds.width / 2;
  const centerY = bounds.y + bounds.height / 2;
  const [dx, dy] = turn(x - centerX, y - centerY, -rotation);
  return Math.abs(dx) <= Math.max(bounds.width, 6) / 2 && Math.abs(dy) <= Math.max(bounds.height, 6) / 2;
}

/**
 * Everything below a point, from front to back. Content of the PDF keeps its place in the order
 * while it is selected, or cycling through three images would never reach the third one.
 */
export function targetsAt(page: PdfPageDescriptor, objects: PdfEditorObject[], point: Point, frontAnnotations: Set<string>): Array<Target & { object?: PdfEditorObject }> {
  const targets: Array<Target & { object?: PdfEditorObject }> = [];
  const add = (target: Target, object?: PdfEditorObject) => { if (contains(object?.bounds || target.bounds, point, object?.rotation)) targets.push({ ...target, object }); };
  const front = (item: PdfEditorObject) => !["edit_image", "edit_annotation"].includes(item.type) && !(item.type === "edit_text" && item.payload.line === undefined);
  for (const item of objects.filter(front).sort((left, right) => right.z_index - left.z_index)) add({ kind: "object", id: item.id, bounds: item.bounds }, item);
  const annotations = [...(page.annotations || [])].reverse();
  const addAnnotations = (inFront: boolean) => {
    for (const annotation of annotations.filter((item) => frontAnnotations.has(item.type) === inFront)) {
      const object = objects.find((item) => item.type === "edit_annotation" && item.payload.xref === annotation.xref);
      if (object?.payload.action !== "delete" && contains(annotation.bounds, point)) targets.push({ kind: "annotation", id: String(annotation.xref), bounds: annotation.bounds, annotation, object });
    }
  };
  addAnnotations(true);
  const paragraphs = new Map<number, PdfBounds[]>();
  (page.text_blocks || []).forEach((block, index) => { const id = paragraphIdOf(block, index); paragraphs.set(id, [...(paragraphs.get(id) || []), block.bounds]); });
  for (const [id, parts] of [...paragraphs].reverse()) {
    const edits = objects.filter((item) => item.type === "edit_text" && item.payload.paragraph_id === id);
    // Lines edited on their own are already in the list.
    if (edits.some((item) => item.payload.line !== undefined && contains(item.bounds, point))) continue;
    add({ kind: "paragraph", id: String(id), bounds: unionBounds(parts) }, edits.find((item) => item.payload.line === undefined));
  }
  for (const image of [...(page.image_blocks || [])].reverse()) {
    add({ kind: "image", id: image.id, bounds: image.bounds }, objects.find((item) => item.type === "edit_image" && item.payload.image_id === image.id));
  }
  addAnnotations(false);
  return targets;
}

/** The target after the selected one, or the first one when none of them is selected. */
export function nextTarget<T extends { object?: PdfEditorObject }>(targets: T[], selectedId: string | undefined): T | undefined {
  const current = selectedId === undefined ? -1 : targets.findIndex((target) => target.object?.id === selectedId);
  return targets.length ? targets[(current + 1) % targets.length] : undefined;
}
