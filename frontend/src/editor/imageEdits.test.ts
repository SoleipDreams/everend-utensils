import { describe, expect, it } from "vitest";
import { blockedBy, boxCrop, changesAll, dragCrop, endCrop, exportedObjects, flipImage, isImageEdited, NO_CROP, pictureArea, readerSide, repeatedChanges, replacedBy, startCrop, turnImage, withBoxCrop } from "./imageEdits";
import type { PdfEditorDocument, PdfEditorObject, PdfPageDescriptor } from "./types";

const bounds = { x: 50, y: 140, width: 120, height: 60 };
const page = (rotation = 0, more: object = {}) => ({ id: "source-0", kind: "source", source_path: "a.pdf", source_index: 0, width: 300, height: 400, rotation, image_blocks: [{ id: "image-d0", bounds, xref: 7, occurrences: 2 }], ...more }) as unknown as PdfPageDescriptor;
const object = (type: string, rotation = 0, payload: object = {}) => ({ id: "one", page_id: "source-0", type, bounds, rotation, z_index: 1, style: {}, payload: type === "edit_image" ? { image_id: "image-d0", original_bounds: bounds, action: "move", ...payload } : { path: "a.png", ...payload } }) as unknown as PdfEditorObject;

/** Cutting the left half of the box, as tests/test_pdf_image_edit.py exports it. */
const HALF = { ...NO_CROP, left: 0.5 };
const CASES: Array<[number, number, boolean, string]> = [
  [0, 0, false, "left"], [0, 0, true, "left"], [90, 0, false, "top"], [180, 0, false, "right"], [270, 0, true, "bottom"], [30, 0, false, "left"],
  [0, 90, false, "left"], [90, 90, false, "top"], [90, 90, true, "top"], [180, 270, true, "right"],
];

describe("crop", () => {
  it("names the sides as the engine does", () => {
    for (const [rotation, pageRotation, flip_x, side] of CASES) {
      const item = object("image", rotation, { flip_x });
      const payload = withBoxCrop(item, page(pageRotation), HALF);
      expect(payload.crop, JSON.stringify([rotation, pageRotation, flip_x])).toEqual({ ...NO_CROP, [side]: 0.5 });
      expect(boxCrop({ ...item, payload }, page(pageRotation))).toEqual(HALF);
    }
    // In an image of the PDF the sides are those of the original place.
    expect(withBoxCrop(object("edit_image", 90, { flip_x: true }), page(), HALF).crop).toEqual({ ...NO_CROP, right: 0.5 });
    expect(withBoxCrop(object("image", 0, { crop: HALF }), page(), NO_CROP)).not.toHaveProperty("crop");
  });

  it("stays on the same part of the picture when it is turned or flipped", () => {
    const item = object("image", 0, { crop: HALF });
    expect(turnImage(item, page(), { rotation: 90 })).toMatchObject({ rotation: 90, payload: { crop: { top: 0.5, left: 0 } } });
    expect(turnImage(item, page(), { flip_x: true })).toMatchObject({ payload: { flip_x: true, crop: { right: 0.5, left: 0 } } });
    expect(turnImage(object("edit_image", 0, { crop: HALF }), page(), { rotation: -90, flip_x: true })).toMatchObject({ rotation: 270, payload: { crop: HALF } });
  });

  it("follows the handle along the sides of a turned image", () => {
    const area = { x: 0, y: 0, width: 100, height: 50 };
    expect(dragCrop(NO_CROP, "w", [25, 0], area, 0)).toEqual({ ...NO_CROP, left: 0.25 });
    expect(dragCrop(NO_CROP, "se", [-10, -10], area, 0)).toEqual({ ...NO_CROP, right: 0.1, bottom: 0.2 });
    expect(dragCrop(NO_CROP, "w", [0, 25], area, 90).left).toBeCloseTo(0.25);
    expect(dragCrop({ ...NO_CROP, right: 0.5 }, "w", [900, 0], area, 0).left).toBeCloseTo(0.48);
    expect(dragCrop(NO_CROP, "n", [0, -30], area, 0).top).toBe(0);
  });

  it("starts at what the page shows of the picture", () => {
    const clipped = page(0, { image_blocks: [{ id: "image-d0", bounds, quad: [[-70, 140], [170, 140], [170, 200], [-70, 200]] }] });
    const area = pictureArea(object("edit_image"), bounds, clipped);
    expect(area).toEqual({ x: -120, y: 0, width: 240, height: 60 });
    const sides = startCrop(NO_CROP, area, bounds);
    expect(sides.left).toBe(0.5);
    expect(endCrop(sides, area, bounds)).toEqual(NO_CROP);
    expect(endCrop({ ...sides, right: 0.1 }, area, bounds)).toEqual({ ...NO_CROP, right: 0.1 });
  });

  it("uses the place of the whole picture, upright on turned pages", () => {
    const size = { width: 100, height: 100 };
    expect(pictureArea(object("image"), bounds, page(), size)).toEqual({ x: 30, y: 0, width: 60, height: 60 });
    expect(pictureArea(object("image", 0, { fit: "fill" }), bounds, page(), size)).toEqual({ x: 0, y: 0, width: 120, height: 60 });
    expect(pictureArea(object("image"), bounds, page(90), { width: 60, height: 120 })).toEqual({ x: 0, y: 0, width: 120, height: 60 });
  });
});

describe("flips and names of the sides", () => {
  it("flips as the reader sees it", () => {
    expect(flipImage(object("image"), page(), "horizontal").payload).toMatchObject({ flip_x: true });
    expect(flipImage(object("image", 90), page(), "horizontal").payload).toMatchObject({ flip_y: true });
    expect(flipImage(object("image"), page(90), "vertical").payload).toMatchObject({ flip_x: true });
    expect(readerSide(object("image"), page(), "left")).toBe("left");
    expect(readerSide(object("image", 90), page(), "top")).toBe("left");
    expect(readerSide(object("image"), page(270), "top")).toBe("right");
  });
});

describe("existing images", () => {
  it("replaces keeping the place and the turn, not the crop of the old picture", () => {
    const { payload } = replacedBy(object("edit_image", 90, { crop: HALF, flip_x: true, opacity: 0.5 }), "b.png");
    expect(payload).toEqual({ image_id: "image-d0", original_bounds: bounds, action: "replace", path: "b.png", fit: "fit", keep_proportion: true, opacity: 0.5 });
  });

  it("knows when an image differs from the page", () => {
    expect(isImageEdited(object("edit_image"))).toBe(false);
    for (const item of [object("edit_image", 90), object("edit_image", 0, { flip_y: true }), object("edit_image", 0, { crop: HALF }), object("edit_image", 0, { opacity: 0.4 }), object("edit_image", 0, { action: "delete" })]) expect(isImageEdited(item)).toBe(true);
  });

  it("does not limit images whose restrictions are unknown", () => {
    expect(blockedBy(object("edit_image"), page(), "move")).toBeUndefined();
    const limited = page(0, { image_blocks: [{ id: "image-d0", bounds, blocked_actions: { move: { code: "image_flat", message: "" } } }] });
    expect(blockedBy(object("edit_image"), limited, "move")).toBe("image_flat");
    expect(blockedBy(object("image"), limited, "move")).toBeUndefined();
  });

  it("changes every appearance only from its original place", () => {
    const all = object("edit_image", 0, { flip_x: true, scope: "all" });
    const moved = { ...all, bounds: { ...bounds, x: 90 } };
    expect([changesAll(all), changesAll(moved)]).toEqual([true, false]);
    expect(JSON.parse(JSON.stringify(exportedObjects([all, moved]))).map((item: PdfEditorObject) => item.payload.scope)).toEqual(["all", undefined]);
    const second = page(0, { id: "source-1", source_index: 1 });
    const document = { pages: [page(), second], objects: [all] } as unknown as PdfEditorDocument;
    expect([...repeatedChanges(document).keys()]).toEqual(["source-1"]);
    const own = { ...object("edit_image", 0, { action: "delete" }), id: "two", page_id: "source-1" };
    expect(repeatedChanges({ ...document, objects: [all, own] }).size).toBe(0);
  });
});
