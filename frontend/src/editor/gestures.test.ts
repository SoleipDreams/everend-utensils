import { describe, expect, it } from "vitest";
import { boundsChanges, nextTarget, resizeBounds, restoreRatio, targetsAt } from "./gestures";
import { createObject } from "./store";
import type { PdfPageDescriptor } from "./types";

const box = { x: 10, y: 20, width: 200, height: 100 };

describe("resizing", () => {
  it("keeps the proportions from a corner unless the resize is free", () => {
    const kept = resizeBounds(box, "se", 50, 0, false);
    expect(kept.width / kept.height).toBeCloseTo(2);
    expect(kept).toMatchObject({ x: 10, y: 20 });
    expect(kept.width).toBeGreaterThan(200);
    expect(resizeBounds(box, "se", 50, 10, true)).toEqual({ x: 10, y: 20, width: 250, height: 110 });
  });

  it("stretches one direction from a side and keeps the opposite side in place", () => {
    expect(resizeBounds(box, "e", 30, 99, false)).toEqual({ x: 10, y: 20, width: 230, height: 100 });
    expect(resizeBounds(box, "n", 99, -10, false)).toEqual({ x: 10, y: 10, width: 200, height: 110 });
    const west = resizeBounds(box, "w", 500, 0, false);
    expect(west.width).toBe(8);
    expect(west.x + west.width).toBeCloseTo(210);
  });

  it("follows the axes of a turned object", () => {
    // Turned by 90 degrees, the right side of the object looks down.
    const turned = resizeBounds(box, "e", 0, 40, false, 90);
    expect(turned.width).toBeCloseTo(240);
    expect(turned.height).toBeCloseTo(100);
    expect(turned.x + turned.width / 2).toBeCloseTo(110);
    expect(turned.y + turned.height / 2).toBeCloseTo(90);
  });

  it("fills the box only when the image was stretched", () => {
    const image = createObject("p", "image", 1, { bounds: box, payload: { path: "a.png", keep_proportion: true } });
    expect(boundsChanges(image, { ...box, width: 400, height: 200 })).toEqual({ bounds: { ...box, width: 400, height: 200 } });
    expect(boundsChanges(image, { ...box, width: 400 }).payload).toMatchObject({ path: "a.png", keep_proportion: false });
  });

  it("restores the proportions without leaving the page", () => {
    expect(restoreRatio({ ...box, height: 30 }, 2, { width: 600, height: 800 })).toEqual(box);
    const tall = restoreRatio({ x: 0, y: 300, width: 300, height: 50 }, 0.5, { width: 300, height: 400 });
    expect(tall).toEqual({ x: 0, y: 0, width: 200, height: 400 });
  });
});

describe("overlapping content", () => {
  const image = (id: string) => ({ id, bounds: { x: 0, y: 0, width: 100, height: 100 } });
  const page: PdfPageDescriptor = {
    id: "p", kind: "source", source_index: 0, width: 300, height: 400, rotation: 0, image_blocks: [image("back"), image("middle"), image("top")],
    text_blocks: [{ text: "Texto", bounds: { x: 0, y: 0, width: 60, height: 12 }, font: "Arial", size: 10, color: 0, paragraph_id: 4 }],
  };

  it("goes through everything from front to back and starts again", () => {
    const stamp = createObject("p", "stamp", 2, { bounds: { x: 0, y: 0, width: 50, height: 50 } });
    const all = targetsAt(page, [stamp], [5, 5], new Set());
    expect(all.map((target) => target.id)).toEqual([stamp.id, "4", "top", "middle", "back"]);
    expect(nextTarget(all, undefined)?.id).toBe(stamp.id);
    expect(nextTarget(all, stamp.id)?.id).toBe("4");
    expect(targetsAt(page, [stamp], [90, 90], new Set()).map((target) => target.id)).toEqual(["top", "middle", "back"]);
    expect(targetsAt(page, [stamp], [200, 200], new Set())).toEqual([]);
  });

  it("reaches the last image although the selected one is an object of the editor", () => {
    const edit = createObject("p", "edit_image", 9, { bounds: image("").bounds, payload: { image_id: "middle" } });
    const targets = targetsAt(page, [edit], [80, 80], new Set());
    expect(nextTarget(targets, edit.id)?.id).toBe("back");
    const last = createObject("p", "edit_image", 9, { bounds: image("").bounds, payload: { image_id: "back" } });
    expect(nextTarget(targetsAt(page, [last], [80, 80], new Set()), last.id)?.id).toBe("top");
  });
});
