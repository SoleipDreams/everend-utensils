import { describe, expect, it } from "vitest";
import { screenToPagePoint } from "./geometry";
import { applyMutation, createHistory, createObject, historyReducer } from "./store";
import { findInDocument, isTextEdited, linePlacement, markedLines, replaceInRuns, replaceMatches } from "./textEdits";
import type { PdfEditorDocument, PdfPageDescriptor } from "./types";

const span = (text: string, x: number, y: number, paragraph: number, flags = 0) => ({ text, bounds: { x, y, width: text.length * 5, height: 11 }, origin: [x, y + 10] as [number, number], font: "Arial", font_xref: 3, size: 10, color: 0, flags, paragraph_id: paragraph });
const page = (id: string, blocks: ReturnType<typeof span>[]): PdfPageDescriptor => ({ id, kind: "source", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: blocks });
const makeDocument = (): PdfEditorDocument => ({
  pages: [page("a", [span("Contrato ", 20, 40, 1), span("ANUAL", 65, 40, 1, 16), span("del año", 20, 54, 1)]), page("b", [span("El contrato termina", 20, 40, 1)])],
  objects: [], document_operations: {},
});

describe("find and replace", () => {
  it("finds across pages, fragments, case and accents", () => {
    expect(findInDocument(makeDocument(), "contrato").map((match) => match.pageId)).toEqual(["a", "b"]);
    const crossing = findInDocument(makeDocument(), "anual del ano");
    expect(crossing).toHaveLength(1);
    expect(crossing[0].rects).toHaveLength(2);
    expect(findInDocument(makeDocument(), "  ")).toEqual([]);
  });

  it("replaces everything in one undo step and keeps the style of each fragment", () => {
    const document = makeDocument();
    let history = createHistory(document);
    history = historyReducer(history, { type: "mutate", mutation: replaceMatches(document, findInDocument(document, "contrato"), "Acuerdo") });
    expect(history.present.objects.map((item) => item.payload.text)).toEqual(["Acuerdo ANUAL del año", "El Acuerdo termina"]);
    expect((history.present.objects[0].payload.runs as Array<{ text: string; flags: number }>)[1]).toMatchObject({ text: "ANUAL", flags: 16 });
    expect(findInDocument(history.present, "contrato")).toEqual([]);
    const again = applyMutation(history.present, replaceMatches(history.present, findInDocument(history.present, "acuerdo"), "Pacto"));
    expect(again.objects).toHaveLength(2);
    expect(historyReducer(history, { type: "undo" }).present).toBe(document);
  });

  it("puts a replacement that crosses fragments in the first one", () => {
    expect(replaceInRuns([{ text: "ab" }, { text: "cd", flags: 16 }], 1, 3, "X")).toEqual([{ text: "aX" }, { text: "d", flags: 16 }]);
  });
});

describe("page geometry", () => {
  it("does not treat a selected paragraph as edited until something changes", () => {
    const document = makeDocument();
    const [object] = applyMutation(document, replaceMatches(document, findInDocument(document, "contrato"), "Contrato")).objects;
    expect(isTextEdited(object)).toBe(false);
    expect(isTextEdited({ ...object, bounds: { ...object.bounds, y: 90 } })).toBe(true);
    expect(linePlacement(object, 2).lineHeight).toBe("28px");
  });

  it("cuts a mark inside one line and covers whole lines when it spans several", () => {
    const { pages } = makeDocument();
    expect(markedLines(pages[0], { x: 30, y: 44, width: 20, height: 3 })).toEqual([{ x: 30, y: 40, width: 20, height: 11 }]);
    expect(markedLines(pages[0], { x: 30, y: 44, width: 20, height: 15 })).toHaveLength(2);
  });

  it("maps the cursor to unrotated coordinates on a turned page", () => {
    // A 300 x 400 page turned 90 degrees is seen as 400 x 300; its top left corner is seen top right.
    const rect = { left: 0, top: 0, width: 400, height: 300 } as DOMRect;
    expect(screenToPagePoint(390, 20, rect, { ...makeDocument().pages[0], rotation: 90 }, 1)).toEqual([20, 10]);
  });

  it("merges consecutive changes of one field and copies annotations with their page", () => {
    const document = { ...makeDocument(), objects: [createObject("a", "note", 1), createObject("a", "form_field", 2)] };
    let history = createHistory(document);
    for (const header of ["H", "Ho", "Hoja"]) history = historyReducer(history, { type: "mutate", mutation: { type: "document-operations", changes: { header } }, coalesce: "header" });
    expect(history.past).toHaveLength(1);
    const copied = applyMutation(document, { type: "duplicate-page", id: "a", newId: "copy" });
    expect(copied.objects.filter((item) => item.page_id === "copy").map((item) => item.type)).toEqual(["note"]);
  });
});
