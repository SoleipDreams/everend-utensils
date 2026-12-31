import { describe, expect, it } from "vitest";
import { screenToPagePoint } from "./geometry";
import { applyMutation, createHistory, createObject, historyReducer } from "./store";
import { buildParagraph, findInDocument, isTextEdited, linePlacement, markedLines, paragraphObject, replaceInRuns, replaceMatches, wholeParagraphEdit } from "./textEdits";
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
    expect(history.present.objects.map((item) => item.payload.text)).toEqual(["Acuerdo ANUAL", "El Acuerdo termina"]);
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

describe("independent lines", () => {
  const address = () => ({ pages: [page("a", [span("Empresa Uno", 20, 40, 1), span("Calle Mayor 123, Madrid", 20, 54, 1), span("Tel. 555", 20, 68, 1)])], objects: [], document_operations: {} }) as PdfEditorDocument;
  const replace = (document: PdfEditorDocument, from: string, to: string) => applyMutation(document, replaceMatches(document, findInDocument(document, from), to));

  it("rewrites only the lines whose text changed", () => {
    const once = replace(address(), "uno", "Dos");
    expect(once.objects).toHaveLength(1);
    expect(once.objects[0]).toMatchObject({ payload: { text: "Empresa Dos", original_text: "Empresa Uno", line: 0, original_bounds: [{ y: 40 }] } });
    const twice = replace(replace(once, "tel.", "Fono"), "dos", "Tres");
    expect(twice.objects.map((item) => item.payload.text)).toEqual(["Empresa Tres", "Fono 555"]);
    expect(findInDocument(twice, "tres calle")).toHaveLength(1);
  });

  it("reflows the paragraph when a line no longer fits, without joining the others", () => {
    const { objects } = replace(replace(address(), "uno", "Dos"), "madrid", "Comunidad Autónoma de Madrid, España");
    expect(objects).toHaveLength(1);
    expect(objects[0].payload.line).toBeUndefined();
    expect(objects[0].payload.text).toBe("Empresa Dos\nCalle Mayor 123, Comunidad Autónoma de Madrid, España\nTel. 555");
  });

  it("keeps the breaks of an address or list and joins a text that wraps", () => {
    const text = (...lines: string[]) => buildParagraph(lines.map((line, index) => span(line, 20, 40 + 14 * index, 1))).text;
    expect(text("Empresa Uno", "Calle Mayor 123, Madrid", "Tel. 555")).toBe("Empresa Uno\nCalle Mayor 123, Madrid\nTel. 555");
    expect(text("- Pan de centeno", "- Leche")).toBe("- Pan de centeno\n- Leche");
    expect(text("Este es un texto que ocupa varias", "líneas y continúa en la siguiente", "hasta terminar aquí")).toBe("Este es un texto que ocupa varias líneas y continúa en la siguiente hasta terminar aquí");
    expect(text("El precio bien-", "conocido")).toBe("El precio bien-conocido");
  });

  it("takes over the edited lines when the whole paragraph is edited by hand", () => {
    const document = replace(address(), "uno", "Dos");
    const next = applyMutation(document, wholeParagraphEdit(document, document.pages[0], 1, 5).mutation);
    expect(next.objects.map((item) => item.payload.text)).toEqual(["Empresa Dos\nCalle Mayor 123, Madrid\nTel. 555"]);
    expect(isTextEdited(next.objects[0])).toBe(true);
  });

  it("finds and replaces texts added by the user", () => {
    const document = { ...address(), objects: [createObject("a", "text", 1, { payload: { text: "Nota uno y uno" } })] };
    expect(findInDocument(document, "uno")).toHaveLength(3);
    expect(replace(document, "uno", "dos").objects.map((item) => item.payload.text)).toEqual(["Nota dos y dos", "Empresa dos"]);
  });
});

describe("page geometry", () => {
  it("does not treat a selected paragraph as edited until something changes", () => {
    const document = makeDocument();
    const object = paragraphObject(document.pages[0], document.pages[0].text_blocks!, 1, 1);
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
