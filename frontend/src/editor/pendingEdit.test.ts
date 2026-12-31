import { describe, expect, it } from "vitest";
import { withBounds, withPending } from "./pendingEdit";
import { applyMutation, createObject } from "./store";
import type { PdfEditorDocument } from "./types";

const empty: PdfEditorDocument = { pages: [], objects: [], document_operations: {} };
const object = createObject("p", "edit_image", 1, { bounds: { x: 0, y: 0, width: 10, height: 10 } });
const pending = { object, mutation: { type: "add-object" as const, object } };

describe("selected content without changes", () => {
  it("enters the document together with its first change", () => {
    const stored = applyMutation(empty, withPending(pending, { type: "update-object", id: object.id, changes: { rotation: 90 } })!);
    expect(stored.objects).toEqual([{ ...object, rotation: 90 }]);
  });

  it("stays out when something else changes or when it is discarded", () => {
    const other = { type: "remove-objects" as const, ids: ["other"] };
    expect(withPending(pending, other)).toBe(other);
    expect(withPending(pending, { type: "remove-objects", ids: [object.id] })).toBeNull();
  });

  it("takes the space found after it was opened", () => {
    const bounds = { x: 0, y: 0, width: 5, height: 10 };
    expect(applyMutation(empty, withBounds(pending, bounds).mutation).objects[0].bounds).toEqual(bounds);
  });
});
