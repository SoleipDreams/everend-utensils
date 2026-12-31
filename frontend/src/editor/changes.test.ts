import { describe, expect, it } from "vitest";
import { difference, listChanges } from "./changes";
import { applyMutation, createObject, type EditorMutation } from "./store";
import { paragraphObject } from "./textEdits";
import { styleChanges } from "./textFormat";
import type { PdfEditorDocument, PdfPageDescriptor } from "./types";

const block = (text: string, y: number, paragraph: number) => ({ text, bounds: { x: 20, y, width: text.length * 5, height: 11 }, origin: [20, y + 10] as [number, number], font: "Arial", font_xref: 3, size: 10, color: 0, flags: 0, paragraph_id: paragraph });
const page = (id: string): PdfPageDescriptor => ({ id, kind: "source", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: [block("Uno dos", 40, 1), block("Tres", 80, 2)] });
const original: PdfEditorDocument = { pages: [page("a"), page("b"), page("c")], objects: [], document_operations: {} };
const paragraph = (id: string, number: number) => paragraphObject(page(id), page(id).text_blocks!.filter((item) => item.paragraph_id === number), 1, number);
const apply = (document: PdfEditorDocument, ...mutations: EditorMutation[]) => mutations.reduce(applyMutation, document);
const typed = (id: string, number: number, text: string) => { const item = paragraph(id, number); return { ...item, payload: { ...item.payload, text, runs: [{ ...(item.payload.runs as object[])[0], text }] } }; };

describe("list of changes", () => {
  it("leaves out what was only selected and says before and after, in the order of the document", () => {
    const moved = paragraph("a", 2);
    const document = { ...original, objects: [typed("b", 1, "Uno tres"), { ...moved, bounds: { ...moved.bounds, x: 60 } }, typed("a", 1, ""), paragraph("c", 1), { ...paragraph("c", 2), ...styleChanges(paragraph("c", 2), { align: "right" }) }] };
    expect(listChanges(document, original).map(({ kind, pageId, before, after }) => [kind, pageId, before, after])).toEqual([
      ["textDeleted", "a", "Uno dos", undefined], ["textMoved", "a", undefined, "Tres"], ["text", "b", "Uno dos", "Uno tres"], ["format", "c", undefined, "Tres"],
    ]);
  });

  it("reverts each one on its own", () => {
    const document = apply({ ...original, objects: [typed("a", 1, "Uno"), createObject("b", "text", 1)] }, { type: "update-page", id: "c", changes: { rotation: 90 } }, { type: "document-operations", changes: { header: "Hola" } });
    const changes = listChanges(document, original);
    expect(changes.map((change) => change.kind)).toEqual(["text", "added", "pageRotated", "header"]);
    changes.forEach((change, index) => {
      const left = listChanges(applyMutation(document, change.revert), original).map((item) => item.key);
      expect(left).toEqual(changes.filter((_, other) => other !== index).map((item) => item.key));
    });
  });

  it("puts deleted and moved pages back in their place", () => {
    const document = apply(original, { type: "remove-pages", ids: ["b"] }, { type: "reorder-page", id: "c", targetIndex: 0 });
    const [removed] = listChanges(document, original);
    expect(removed).toMatchObject({ kind: "pageRemoved", before: "2" });
    const order = listChanges(document, original).find((change) => change.kind === "pageOrder")!;
    const restored = apply(document, order.revert);
    expect(apply(restored, listChanges(restored, original)[0].revert).pages.map((item) => item.id)).toEqual(["a", "b", "c"]);
  });

  it("shows the words that differ", () => {
    expect(difference("El total es 10 euros", "El total es 12 euros")).toEqual({ lead: "El total es ", removed: "10", added: "12", tail: " euros" });
    expect(difference("abc", "abc def")).toMatchObject({ removed: "", added: " def" });
  });
});
