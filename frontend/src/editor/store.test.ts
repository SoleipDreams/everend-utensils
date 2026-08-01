import { describe, expect, it } from "vitest";
import { applyMutation, createHistory, historyReducer } from "./store";
import type { PdfEditorDocument } from "./types";

const source: PdfEditorDocument = {
  pages: [
    { id: "a", kind: "source", source_index: 0, width: 612, height: 792, rotation: 0 },
    { id: "b", kind: "source", source_index: 1, width: 612, height: 792, rotation: 0 },
  ],
  objects: [],
  document_operations: {},
};

describe("PDF editor history", () => {
  it("reorders pages by stable id and supports undo/redo", () => {
    let history = createHistory(source);
    history = historyReducer(history, { type: "mutate", mutation: { type: "reorder-page", id: "b", targetIndex: 0 } });
    expect(history.present.pages.map((page) => page.id)).toEqual(["b", "a"]);
    history = historyReducer(history, { type: "undo" });
    expect(history.present.pages.map((page) => page.id)).toEqual(["a", "b"]);
    history = historyReducer(history, { type: "redo" });
    expect(history.present.pages.map((page) => page.id)).toEqual(["b", "a"]);
  });

  it("does not allow deleting every page", () => {
    const result = applyMutation(source, { type: "remove-pages", ids: ["a", "b"] });
    expect(result.pages).toHaveLength(2);
  });

  it("removes objects that belong to a deleted page", () => {
    const withObject: PdfEditorDocument = {
      ...source,
      objects: [{
        id: "text", page_id: "a", type: "text", bounds: { x: 0, y: 0, width: 10, height: 10 },
        rotation: 0, z_index: 1, style: {}, payload: { text: "hello" },
      }],
    };
    const result = applyMutation(withObject, { type: "remove-pages", ids: ["a"] });
    expect(result.pages.map((page) => page.id)).toEqual(["b"]);
    expect(result.objects).toEqual([]);
  });

  it("commits a multi-selection transform as one reversible mutation", () => {
    const objects: PdfEditorDocument = {
      ...source,
      objects: ["one", "two"].map((id, index) => ({
        id, page_id: "a", type: "text" as const,
        bounds: { x: index * 20, y: 10, width: 10, height: 10 },
        rotation: 0, z_index: index, style: {}, payload: { text: id },
      })),
    };
    let history = createHistory(objects);
    history = historyReducer(history, { type: "mutate", mutation: { type: "update-objects", changes: {
      one: { bounds: { x: 15, y: 25, width: 10, height: 10 } },
      two: { bounds: { x: 35, y: 25, width: 10, height: 10 } },
    } } });
    expect(history.present.objects.map((item) => item.bounds.y)).toEqual([25, 25]);
    history = historyReducer(history, { type: "undo" });
    expect(history.present.objects.map((item) => item.bounds.y)).toEqual([10, 10]);
  });
});
