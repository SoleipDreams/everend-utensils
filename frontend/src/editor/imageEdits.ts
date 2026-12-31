import { sameBounds, type Point } from "./geometry";
import type { PdfBounds, PdfEditorDocument, PdfEditorObject, PdfImageBlock, PdfPageDescriptor } from "./types";

/**
 * What the image tools store in an object, in the terms of the engine (src/processors/pdf_image_edit.py).
 *
 * A crop is the part removed from each side, from 0 to 1. In an image of the PDF the sides are those of the
 * original place. In a new image, or one that takes the place of another, they are the ones seen on the page
 * once it is flipped and turned. The tools work with a third point of view, the box of the object before
 * turning it, because that is where the handles are.
 */
export type Sides = { left: number; top: number; right: number; bottom: number };
export type Side = keyof Sides;
export type Fit = "fit" | "fill" | "stretch";
type Axes = [number, number, number, number];

export const SIDES: Side[] = ["left", "top", "right", "bottom"];
export const NO_CROP: Sides = { left: 0, top: 0, right: 0, bottom: 0 };
const UNCHANGED: Axes = [1, 0, 0, 1];
/** Every image has to keep something visible. */
const MIN_SHARE = 0.02;

export function isImage(item: PdfEditorObject | undefined): item is PdfEditorObject { return Boolean(item && ["image", "signature_visual", "edit_image"].includes(item.type)); }

/** The image comes from a file, instead of being one that the PDF already had. */
export function hasFile(item: PdfEditorObject) { return item.type !== "edit_image" || item.payload.action === "replace"; }

export function imageBlock(item: PdfEditorObject, page: PdfPageDescriptor | undefined): PdfImageBlock | undefined {
  return item.type === "edit_image" ? page?.image_blocks?.find((block) => block.id === item.payload.image_id) : undefined;
}

/** Why the engine cannot do something with an image of the PDF. Images that come from a file have no limits. */
export function blockedBy(item: PdfEditorObject, page: PdfPageDescriptor | undefined, action: string): string | undefined {
  return imageBlock(item, page)?.blocked_actions?.[action]?.code;
}

export function fitOf(payload: Record<string, unknown>): Fit { return (payload.fit as Fit | undefined) || (payload.keep_proportion === false ? "stretch" : "fit"); }
export function withFit(payload: Record<string, unknown>, fit: Fit) { return { ...payload, fit, keep_proportion: fit !== "stretch" }; }

function turned(degrees: number): Axes {
  const angle = degrees * Math.PI / 180;
  const [cos, sin] = [Math.cos(angle), Math.sin(angle)].map((value) => Math.round(value * 1e12) / 1e12);
  return [cos, sin, -sin, cos];
}

function multiply([a, b, c, d]: Axes, [e, f, g, h]: Axes): Axes { return [a * e + b * g, a * f + b * h, c * e + d * g, c * f + d * h]; }

/** Side of the page where each side of the picture is, with the same rule as the engine. */
function seenSides([a, b, c, d]: Axes): Record<Side, Side> {
  const [left, right] = Math.abs(a) >= Math.abs(b) ? (a > 0 ? ["left", "right"] : ["right", "left"]) : (b > 0 ? ["top", "bottom"] : ["bottom", "top"]);
  const [top, bottom] = Math.abs(a) >= Math.abs(b) ? (d > 0 ? ["top", "bottom"] : ["bottom", "top"]) : (c > 0 ? ["left", "right"] : ["right", "left"]);
  return { left, right, top, bottom } as Record<Side, Side>;
}

function places(item: PdfEditorObject, pageRotation: number) {
  const flip: Axes = [item.payload.flip_x ? -1 : 1, 0, 0, item.payload.flip_y ? -1 : 1];
  // Pictures from a file are drawn upright for the reader of a turned page.
  const boxed = multiply(hasFile(item) ? turned(-pageRotation) : UNCHANGED, flip);
  return { box: seenSides(boxed), stored: seenSides(hasFile(item) ? multiply(boxed, turned(item.rotation)) : UNCHANGED) };
}

function relabel(crop: Partial<Sides>, from: Record<Side, Side>, to: Record<Side, Side>): Sides {
  const result = { ...NO_CROP };
  for (const side of SIDES) result[to[side]] = crop[from[side]] || 0;
  return result;
}

/** The crop as seen in the box of the object, before turning it. */
export function boxCrop(item: PdfEditorObject, page: PdfPageDescriptor): Sides {
  const { box, stored } = places(item, page.rotation);
  return relabel((item.payload.crop as Partial<Sides> | undefined) || NO_CROP, stored, box);
}

export function withBoxCrop(item: PdfEditorObject, page: PdfPageDescriptor, crop: Sides): Record<string, unknown> {
  const { box, stored } = places(item, page.rotation);
  const sides = relabel(crop, box, stored);
  const { crop: _previous, ...payload } = item.payload;
  return SIDES.some((side) => sides[side] > 0.001) ? { ...payload, crop: Object.fromEntries(SIDES.map((side) => [side, Math.round(Math.max(0, sides[side]) * 1e5) / 1e5])) } : payload;
}

/** Turning or flipping keeps the same part of the picture, although it ends up at another side of the page. */
export function turnImage(item: PdfEditorObject, page: PdfPageDescriptor, change: { rotation?: number; flip_x?: boolean; flip_y?: boolean }, pageRotation = page.rotation): Partial<PdfEditorObject> {
  const { rotation = item.rotation, ...flips } = change;
  const next: PdfEditorObject = { ...item, rotation: ((rotation % 360) + 360) % 360, payload: { ...item.payload, ...flips } };
  const crop = item.payload.crop as Partial<Sides> | undefined;
  if (crop) next.payload = { ...next.payload, crop: relabel(crop, places(item, page.rotation).stored, places(next, pageRotation).stored) };
  return { rotation: next.rotation, payload: next.payload };
}

/** The reader sees the page turned, so left and right may be the vertical axis of the object. */
export function flipImage(item: PdfEditorObject, page: PdfPageDescriptor, direction: "horizontal" | "vertical"): Partial<PdfEditorObject> {
  const sideways = Math.round((item.rotation + page.rotation) / 90) % 2 !== 0;
  const axis = (direction === "horizontal") !== sideways ? "flip_x" : "flip_y";
  return turnImage(item, page, { [axis]: !item.payload[axis] });
}

/** Side of the box that the reader sees at each side. */
export function readerSide(item: PdfEditorObject, page: PdfPageDescriptor, side: Side): Side {
  const clockwise: Side[] = ["top", "right", "bottom", "left"];
  const steps = Math.round((item.rotation + page.rotation) / 90);
  return clockwise[(((clockwise.indexOf(side) - steps) % 4) + 4) % 4];
}

/** Area of the whole picture inside the box of the object, in page points from its corner. It may stick out. */
export function pictureArea(item: PdfEditorObject, bounds: PdfBounds, page: PdfPageDescriptor, size?: { width: number; height: number }): PdfBounds {
  const box = { x: 0, y: 0, width: bounds.width, height: bounds.height };
  if (hasFile(item)) {
    if (fitOf(item.payload) !== "fit" || !size) return box;
    const [width, height] = page.rotation % 180 ? [size.height, size.width] : [size.width, size.height];
    const scale = Math.min(bounds.width / width, bounds.height / height);
    return { x: (bounds.width - width * scale) / 2, y: (bounds.height - height * scale) / 2, width: width * scale, height: height * scale };
  }
  const quad = imageBlock(item, page)?.quad;
  const original = item.payload.original_bounds as PdfBounds;
  if (!quad?.length) return box;
  const xs = quad.map(([x]) => x);
  const ys = quad.map(([, y]) => y);
  const [scaleX, scaleY] = [bounds.width / original.width, bounds.height / original.height];
  const area = { x: (Math.min(...xs) - original.x) * scaleX, y: (Math.min(...ys) - original.y) * scaleY, width: (Math.max(...xs) - Math.min(...xs)) * scaleX, height: (Math.max(...ys) - Math.min(...ys)) * scaleY };
  if (item.payload.flip_x) area.x = bounds.width - area.x - area.width;
  if (item.payload.flip_y) area.y = bounds.height - area.y - area.height;
  return area;
}

export function croppedArea(area: PdfBounds, crop: Sides): PdfBounds {
  return { x: area.x + area.width * crop.left, y: area.y + area.height * crop.top, width: area.width * (1 - crop.left - crop.right), height: area.height * (1 - crop.top - crop.bottom) };
}

/** What a page or a clip already hides of the picture. */
function hiddenSides(area: PdfBounds, bounds: PdfBounds): Sides {
  return {
    left: Math.max(0, -area.x / area.width), top: Math.max(0, -area.y / area.height),
    right: Math.max(0, (area.x + area.width - bounds.width) / area.width), bottom: Math.max(0, (area.y + area.height - bounds.height) / area.height),
  };
}

/** The handles start at what is visible, not at the part that the page hides. */
export function startCrop(crop: Sides, area: PdfBounds, bounds: PdfBounds): Sides {
  const hidden = hiddenSides(area, bounds);
  return Object.fromEntries(SIDES.map((side) => [side, Math.max(crop[side], hidden[side])])) as Sides;
}

export function endCrop(crop: Sides, area: PdfBounds, bounds: PdfBounds): Sides {
  const hidden = hiddenSides(area, bounds);
  return Object.fromEntries(SIDES.map((side) => [side, crop[side] <= hidden[side] + 0.001 ? 0 : crop[side]])) as Sides;
}

export function setSide(crop: Sides, side: Side, value: number): Sides {
  const opposite: Record<Side, Side> = { left: "right", right: "left", top: "bottom", bottom: "top" };
  return { ...crop, [side]: Math.max(0, Math.min(1 - MIN_SHARE - crop[opposite[side]], value)) };
}

/** Move the sides that a handle names. The displacement is in page points, along the axes of the page. */
export function dragCrop(crop: Sides, handle: string, [dx, dy]: Point, area: PdfBounds, rotation: number): Sides {
  const angle = -rotation * Math.PI / 180;
  const x = (dx * Math.cos(angle) - dy * Math.sin(angle)) / area.width;
  const y = (dx * Math.sin(angle) + dy * Math.cos(angle)) / area.height;
  let next = crop;
  if (handle.includes("w")) next = setSide(next, "left", crop.left + x);
  if (handle.includes("e")) next = setSide(next, "right", crop.right - x);
  if (handle.includes("n")) next = setSide(next, "top", crop.top + y);
  if (handle.includes("s")) next = setSide(next, "bottom", crop.bottom - y);
  return next;
}

/** An existing image only needs drawing once it differs from the page below. */
export function isImageEdited(item: PdfEditorObject) {
  const { action, flip_x, flip_y, crop, opacity, original_bounds } = item.payload;
  return action !== "move" || Boolean(flip_x || flip_y || crop) || opacity !== undefined || item.rotation % 360 !== 0 || !sameBounds(item.bounds, original_bounds as PdfBounds);
}

/** The payload of an image that takes the place of another. What was cropped or flipped belonged to the old one. */
export function replacedBy(item: PdfEditorObject, path: string): Partial<PdfEditorObject> {
  const { crop: _crop, flip_x: _x, flip_y: _y, ...payload } = item.payload;
  return { payload: withFit({ ...payload, ...(item.type === "edit_image" ? { action: "replace" } : {}), path }, "fit") };
}

/** The engine changes every appearance of an image only while this one stays in its place. */
export function changesAll(item: PdfEditorObject) {
  const original = item.payload.original_bounds as PdfBounds | undefined;
  return item.type === "edit_image" && item.payload.scope === "all" && Boolean(original) && inPlace(item);
}

export function inPlace(item: PdfEditorObject) {
  const original = item.payload.original_bounds as PdfBounds;
  return (["x", "y", "width", "height"] as const).every((key) => Math.abs(item.bounds[key] - original[key]) <= 0.04);
}

/** The objects as the engine accepts them. */
export function exportedObjects(objects: PdfEditorObject[]): PdfEditorObject[] {
  return objects.map((item) => item.payload.scope === undefined || changesAll(item) ? item : { ...item, payload: { ...item.payload, scope: undefined } });
}

/** Previews of a change in the other places where its image appears, by page. They are not part of the document. */
export function repeatedChanges({ pages, objects }: PdfEditorDocument): Map<string, PdfEditorObject[]> {
  const result = new Map<string, PdfEditorObject[]>();
  for (const item of objects.filter((object) => changesAll(object) && isImageEdited(object))) {
    const origin = pages.find((page) => page.id === item.page_id);
    const xref = imageBlock(item, origin)?.xref;
    if (!origin || !xref) continue;
    for (const page of pages.filter((candidate) => candidate.kind === "source" && candidate.source_path === origin.source_path)) {
      for (const block of page.image_blocks || []) {
        if (block.xref !== xref || (page.id === item.page_id && block.id === item.payload.image_id)) continue;
        if (objects.some((object) => object.type === "edit_image" && object.page_id === page.id && object.payload.image_id === block.id && isImageEdited(object))) continue;
        result.set(page.id, [...(result.get(page.id) || []), { ...item, id: `${item.id}@${page.id}-${block.id}`, page_id: page.id, bounds: block.bounds, locked: true, payload: { ...item.payload, image_id: block.id, original_bounds: block.bounds } }]);
      }
    }
  }
  return result;
}
