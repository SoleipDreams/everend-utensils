import { useEffect, useRef, useState } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open } from "@tauri-apps/plugin-dialog";
import type { CropDraft } from "./ImageCropper";
import { reasonText } from "./ImageTools";
import { blockedBy, boxCrop, endCrop, hasFile, isImage, pictureArea, replacedBy, startCrop, withBoxCrop, withFit, type Sides } from "./imageEdits";
import { screenToPagePoint, type Point } from "./geometry";
import { targetsAt } from "./gestures";
import type { EditorLabels } from "./labels";
import { cleanPastedImages, clipboardImage, PASTE_LIMIT_MB, storePastedImage } from "./pastedImages";
import { imageSize } from "./sources";
import { createObject, type EditorMutation } from "./store";
import type { PdfBounds, PdfEditorDocument, PdfEditorObject, PdfPageDescriptor } from "./types";

export const IMAGE_FILTERS = [{ name: "Images", extensions: ["png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"] }];
/** Two presses closer than this are a double click. */
const DOUBLE_CLICK_MS = 600;
/** A picture that fills the page is its background, so dropping something on it means adding, not replacing. */
const BACKGROUND_SHARE = 0.6;
const NO_ANNOTATIONS = new Set<string>();

export function fileName(path: string) { return path.split(/[\\/]/).pop() || path; }

type Setup = {
  document: PdfEditorDocument; activePage: PdfPageDescriptor | undefined; selected: PdfEditorObject | undefined; zoom: number; labels: EditorLabels;
  /** A dialog is open, or a tool is in use, so drops and pastes do not belong to the page. */
  busy: boolean;
  /** The object is in the document, or it is selected and will enter it with its first change. */
  isPresent: (id: string) => boolean;
  mutate: (mutation: EditorMutation) => void; insert: (object: PdfEditorObject) => void; select: (page: PdfPageDescriptor, id: string) => void;
  nextLayer: () => number; notify: (text: string) => void; onPasteObject: () => void;
};

/** Everything that brings an image to the page or changes the one that is there, apart from dragging it. */
export function useImageTools(setup: Setup) {
  const latest = useRef(setup);
  latest.current = setup;
  const { document, selected, labels: c } = setup;
  const [crop, setCrop] = useState<CropDraft | null>(null);
  const [target, setTarget] = useState<{ pageId: string; bounds: PdfBounds } | null>(null);
  const press = useRef<{ time: number; object: PdfEditorObject; x: number; y: number } | null>(null);
  const emptyPoint = useRef<{ pageId: string; point: Point } | null>(null);
  const activeCrop = crop && selected?.id === crop.id ? crop : null;

  useEffect(() => { void cleanPastedImages(); }, []);
  // The handles belong to the image as it was when they appeared.
  useEffect(() => { setCrop(null); }, [selected]);

  async function readable(path: string) {
    try { return await imageSize(path); } catch (reason) {
      latest.current.notify(c.imageUnreadable.replace("{name}", fileName(path)).replace("{reason}", reason instanceof Error ? reason.message : String(reason)));
      return null;
    }
  }

  async function pick() {
    const chosen = await open({ multiple: false, directory: false, filters: IMAGE_FILTERS });
    return typeof chosen === "string" ? chosen : null;
  }

  async function add(type: "image" | "signature_visual", path: string, page: PdfPageDescriptor, center: Point = [page.width / 2, page.height / 2]) {
    const file = await readable(path);
    if (!file) return null;
    // On a turned page the picture is upright for the reader, so its box is the other way round.
    const size = page.rotation % 180 ? { width: file.height, height: file.width } : file;
    const scale = Math.min((type === "image" ? 260 : 180) / file.width, 260 / file.height, page.width * 0.8 / size.width, page.height * 0.8 / size.height);
    const width = size.width * scale;
    const height = size.height * scale;
    const within = (value: number, length: number, limit: number) => Math.max(0, Math.min(limit - length, value - length / 2));
    const object = createObject(page.id, type, latest.current.nextLayer(), { bounds: { x: within(center[0], width, page.width), y: within(center[1], height, page.height), width, height }, payload: withFit({ path }, "fit") });
    latest.current.insert(object);
    return object;
  }

  /** Why the image cannot be replaced, or nothing. */
  function obstacle(object: PdfEditorObject) {
    if (object.locked) return c.imageLocked;
    const code = blockedBy(object, latest.current.document.pages.find((page) => page.id === object.page_id), "replace");
    return code && reasonText(code, c);
  }

  async function replace(object: PdfEditorObject, path: string) {
    if (!await readable(path)) return;
    const { isPresent, mutate, select, document: current } = latest.current;
    const page = current.pages.find((item) => item.id === object.page_id);
    if (!page) return;
    if (isPresent(object.id)) mutate({ type: "update-object", id: object.id, changes: replacedBy(object, path) });
    else mutate({ type: "add-object", object: { ...object, ...replacedBy(object, path) } });
    select(page, object.id);
  }

  async function replaceFromDialog(object: PdfEditorObject) {
    const reason = obstacle(object);
    if (reason) { latest.current.notify(reason); return; }
    const path = await pick();
    if (path) await replace(object, path);
  }

  /** What an image dropped at a point would replace. */
  function imageAt(page: PdfPageDescriptor, point: Point): PdfEditorObject | null {
    const { document: current, selected: chosen } = latest.current;
    for (const { object, kind, id, bounds } of targetsAt(page, current.objects.filter((item) => item.page_id === page.id), point, NO_ANNOTATIONS)) {
      if (kind === "object" && object?.type !== "image") continue;
      if (kind !== "object" && kind !== "image") continue;
      if (object?.payload.action === "delete") continue;
      const area = object?.bounds || bounds;
      if (area.width * area.height > page.width * page.height * BACKGROUND_SHARE && (!object || object.id !== chosen?.id)) continue;
      return object || originalImage(page, id, bounds, latest.current.nextLayer());
    }
    return null;
  }

  /** Page below a point of the window. */
  function pageAtPoint(x: number, y: number): { page: PdfPageDescriptor; point: Point } | null {
    for (const element of window.document.querySelectorAll<HTMLElement>(".pdf-page-workspace .editor-overlay")) {
      const rect = element.getBoundingClientRect();
      const page = latest.current.document.pages.find((item) => item.id === element.dataset.pageId);
      if (page && x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) return { page, point: screenToPagePoint(x, y, rect, page, latest.current.zoom) };
    }
    return null;
  }

  async function drop(paths: string[], x: number, y: number) {
    const extension = (path: string) => path.split(".").pop()?.toLowerCase() || "";
    const images = paths.filter((path) => IMAGE_FILTERS[0].extensions.includes(extension(path)));
    const other = paths.find((path) => !images.includes(path));
    if (other) latest.current.notify(extension(other) === "pdf" ? c.dropPdf : c.dropUnsupported.replace("{name}", fileName(other)).replace("{formats}", "PNG, JPG, WEBP, BMP, TIFF"));
    if (!images.length) return;
    const place = pageAtPoint(x, y);
    if (!place) { latest.current.notify(c.dropOutside); return; }
    const existing = images.length === 1 ? imageAt(place.page, place.point) : null;
    if (existing) {
      const reason = obstacle(existing);
      if (reason) latest.current.notify(reason); else await replace(existing, images[0]);
      return;
    }
    for (const [index, path] of images.entries()) await add("image", path, place.page, [place.point[0] + index * 14, place.point[1] + index * 14]);
  }

  async function paste(file: File) {
    const { selected: chosen, activePage: page, notify } = latest.current;
    if (file.size > PASTE_LIMIT_MB * 1024 * 1024) { notify(c.pasteTooLarge.replace("{limit}", String(PASTE_LIMIT_MB))); return; }
    const replaced = isImage(chosen) && chosen.type !== "signature_visual" ? chosen : null;
    const reason = replaced && obstacle(replaced);
    if (reason) { notify(reason); return; }
    let path: string;
    try { path = await storePastedImage(file); } catch (failure) {
      notify(c.pasteFailed.replace("{reason}", failure instanceof Error ? failure.message : String(failure)));
      return;
    }
    if (replaced) await replace(replaced, path);
    else if (page) await add("image", path, page, emptyPoint.current?.pageId === page.id ? emptyPoint.current.point : undefined);
  }

  const actions = useRef({ drop, paste, imageAt, pageAtPoint });
  actions.current = { drop, paste, imageAt, pageAtPoint };

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void getCurrentWindow().onDragDropEvent?.(({ payload }) => {
      if (payload.type === "leave") { setTarget(null); return; }
      // The position arrives in pixels of the screen, not of the page.
      const [x, y] = [payload.position.x / (window.devicePixelRatio || 1), payload.position.y / (window.devicePixelRatio || 1)];
      if (payload.type === "drop") {
        setTarget(null);
        if (payload.paths.length && !latest.current.busy) void actions.current.drop(payload.paths, x, y);
        return;
      }
      const place = latest.current.busy ? null : actions.current.pageAtPoint(x, y);
      const bounds = place && actions.current.imageAt(place.page, place.point)?.bounds;
      setTarget((current) => !place || !bounds ? null : current?.pageId === place.page.id && current.bounds === bounds ? current : { pageId: place.page.id, bounds });
    }).then((cleanup) => { if (disposed) cleanup(); else unlisten = cleanup; });
    const onPaste = (event: ClipboardEvent) => {
      const field = event.target as HTMLElement | null;
      if (latest.current.busy || field?.matches?.("input, textarea, select") || field?.closest?.('[contenteditable="true"]')) return;
      const file = clipboardImage(event.clipboardData);
      event.preventDefault();
      if (file) void actions.current.paste(file); else latest.current.onPasteObject();
    };
    window.addEventListener("paste", onPaste);
    return () => { disposed = true; unlisten?.(); window.removeEventListener("paste", onPaste); };
  }, []);

  async function beginCrop() {
    const page = document.pages.find((item) => item.id === selected?.page_id);
    if (!isImage(selected) || !page) return;
    const size = hasFile(selected) ? await readable(String(selected.payload.path || "")) : undefined;
    if (size === null) return;
    const area = pictureArea(selected, selected.bounds, page, size);
    setCrop({ id: selected.id, area, sides: startCrop(boxCrop(selected, page), area, selected.bounds) });
  }

  function applyCrop() {
    const page = document.pages.find((item) => item.id === selected?.page_id);
    setCrop(null);
    if (!activeCrop || !selected || !page) return;
    const payload = withBoxCrop(selected, page, endCrop(activeCrop.sides, activeCrop.area, selected.bounds));
    if (JSON.stringify(payload.crop) !== JSON.stringify(selected.payload.crop)) latest.current.mutate({ type: "update-object", id: selected.id, changes: { payload } });
  }

  return {
    readable, replaceFromDialog, crop: activeCrop, beginCrop, applyCrop, dropTarget: target,
    changeCrop: (sides: Sides) => setCrop((current) => current && { ...current, sides }),
    cancelCrop: () => setCrop(null),
    addFromDialog: async (type: "image" | "signature_visual") => {
      const path = await pick();
      const page = latest.current.activePage;
      return path && page ? add(type, path, page) : null;
    },
    /** A second click selects what is below, so the first press says which image was meant. */
    pressed: (object: PdfEditorObject, x: number, y: number) => {
      const last = press.current;
      if (last && Date.now() - last.time < DOUBLE_CLICK_MS && Math.hypot(x - last.x, y - last.y) < 6) return;
      press.current = { time: Date.now(), object, x, y };
    },
    doubleClicked: () => {
      const last = press.current;
      press.current = null;
      if (!last || activeCrop || Date.now() - last.time > 2 * DOUBLE_CLICK_MS || !["image", "edit_image"].includes(last.object.type)) return;
      const stored = latest.current.document.objects.find((item) => item.id === last.object.id) || last.object;
      if (stored.payload.action !== "delete") void replaceFromDialog(stored);
    },
    pressedEmpty: (pageId: string, point: Point) => { press.current = null; emptyPoint.current = { pageId, point }; },
  };
}

/** An image of the PDF as an object of the editor. */
export function originalImage(page: PdfPageDescriptor, imageId: string, bounds: PdfBounds, layer: number): PdfEditorObject {
  return createObject(page.id, "edit_image", layer, { bounds, payload: { image_id: imageId, original_bounds: bounds, action: "move" } });
}
