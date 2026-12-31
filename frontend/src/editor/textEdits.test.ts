import { describe, expect, it } from "vitest";
import { screenToPagePoint } from "./geometry";
import { applyMutation, createHistory, createObject, historyReducer } from "./store";
import { buildParagraph, findInDocument, findInText, isTextEdited, keysAfterReplace, linePlacement, markedLines, matchKey, neighborParagraph, paragraphObject, replaceInRuns, replaceMatches, sameRuns, wholeParagraphEdit } from "./textEdits";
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

describe("options of the search", () => {
  it("can respect the case and look for whole words", () => {
    const document: PdfEditorDocument = { pages: [page("a", [span("Contrato contrato contratos subcontrato", 20, 40, 1)])], objects: [], document_operations: {} };
    expect(findInDocument(document, "contrato")).toHaveLength(4);
    expect(findInDocument(document, "contrato", { matchCase: true })).toHaveLength(3);
    expect(findInDocument(document, "contrato", { wholeWord: true })).toHaveLength(2);
    const [match, ...rest] = findInDocument(document, "contrato", { matchCase: true, wholeWord: true });
    expect(rest).toEqual([]);
    expect(match).toMatchObject({ before: "Contrato ", found: "contrato", after: " contratos subcontrato" });
  });

  it("treats accents, digits and underscores as part of a word", () => {
    expect(findInText("año a_o a1 a, (a)", "a", { wholeWord: true })).toEqual([[11, 12], [15, 16]]);
    expect(findInText("caf\u00e9 cafe\u0301", "caf", { wholeWord: true })).toEqual([]);
  });

  it("keeps skipping the same matches after the others are replaced", () => {
    const document: PdfEditorDocument = { pages: [page("a", [span("uno uno uno", 20, 40, 1)])], objects: [], document_operations: {} };
    const [first, second, third] = findInDocument(document, "uno");
    const keys = keysAfterReplace([second], [first, third], "cuatro".length);
    const next = applyMutation(document, replaceMatches(document, [first, third], "cuatro"));
    expect(next.objects[0].payload.text).toBe("cuatro uno cuatro");
    expect(findInDocument(next, "uno").map(matchKey)).toEqual(keys);
  });
});

describe("space for the text", () => {
  const source = page("a", [span("Celda", 20, 40, 1)]);
  const parts = source.text_blocks!;

  it("does not grow over lines and boxes", () => {
    const free = paragraphObject(source, parts, 1, 1).bounds;
    expect(free.width).toBeGreaterThan(200);
    const drawn = paragraphObject(source, parts, 1, 1, [{ x: 90, y: 30, width: 0, height: 40 }, { x: 10, y: 58, width: 80, height: 0 }]).bounds;
    expect(drawn.x + drawn.width).toBeLessThan(90);
    expect(drawn.y + drawn.height).toBeLessThan(58);
  });

  it("is not reduced by the background box that the text is on", () => {
    const text = { x: 20, y: 40, width: 25, height: 11 };
    const box = [{ x: 10, y: 35, width: 100, height: 0 }, { x: 110, y: 35, width: 0, height: 20 }, { x: 10, y: 55, width: 100, height: 0 }, { x: 10, y: 35, width: 0, height: 20 }];
    const { bounds } = paragraphObject(source, parts, 1, 1, box);
    expect(bounds.width).toBeGreaterThan(text.width);
    expect(bounds.x + bounds.width).toBeLessThan(110);
    expect(bounds.y + bounds.height).toBeLessThan(55);
  });
});

describe("moving between paragraphs", () => {
  it("follows the document from page to page and stops at its ends", () => {
    const document: PdfEditorDocument = { pages: [page("a", [span("Uno", 20, 40, 1), span("Dos", 20, 80, 2)]), page("empty", []), page("b", [span("Tres", 20, 40, 1)])], objects: [], document_operations: {} };
    const move = (id: string, paragraph: number, direction: 1 | -1) => { const next = neighborParagraph(document, id, paragraph, direction); return next && [next.page.id, next.id]; };
    expect(move("a", 1, 1)).toEqual(["a", 2]);
    expect(move("a", 2, 1)).toEqual(["b", 1]);
    expect(move("b", 1, -1)).toEqual(["a", 2]);
    expect(move("b", 1, 1)).toBeUndefined();
    expect(move("a", 1, -1)).toBeUndefined();
  });
});

it("compares text by its characters and style, not by its fragments", () => {
  const run = { text: "ab", font_xref: 1, size: 10, color: 0, flags: 0 };
  expect(sameRuns([run], [{ ...run, text: "a" }, { ...run, text: "b" }])).toBe(true);
  expect(sameRuns([run], [{ ...run, flags: 16 }])).toBe(false);
});

describe("hyphens when searching", () => {
  it("finds a number whose hyphen came as an optional hyphen", () => {
    expect(findInText("Factura F001\u00ad0001234", "F001-0001234")).toEqual([[8, 20]]);
  });
});

describe("accents when searching", () => {
  const found = (text: string, query: string) => findInText(text, query).map(([start, end]) => text.slice(start, end));

  it("finds accented letters when they are typed without accents, and only those when typed with them", () => {
    expect(found("año ano Año", "ano")).toEqual(["año", "ano", "Año"]);
    expect(found("año ano Año", "año")).toEqual(["año", "Año"]);
    expect(found("ёлка елка", "елка")).toEqual(["ёлка", "елка"]);
  });

  it("does the same when the accent is stored apart from its letter", () => {
    expect(found("cafe\u0301 solo", "café")).toEqual(["cafe\u0301"]);
    expect(found("cafe\u0301 solo", "cafe")).toEqual(["cafe\u0301"]);
  });

  it("does not take a letter for another in scripts whose marks are not accents", () => {
    expect(found("각 가", "가")).toEqual(["가"]);
    expect(found("が か", "か")).toEqual(["か"]);
  });
});

describe("how the original paragraph is laid out", () => {
  const laid = (alignment: string, x: number, paragraph = 1) => ({ ...span("Título", x, 40, paragraph), alignment }) as ReturnType<typeof span>;

  it("starts from the alignment of the paragraph without moving its box", () => {
    const parts = [laid("center", 135)];
    const item = paragraphObject(page("a", parts), parts, 1, 1);
    expect(item).toMatchObject({ style: { align: "center" }, bounds: { x: 135, width: 30 }, payload: { original_align: "center" } });
    // The text is written with room at both sides.
    const placement = linePlacement(item, 2)!;
    expect(placement.left).toBeLessThan(0);
    expect(placement.width).toBeCloseTo(60 - 2 * placement.left!);
    expect(linePlacement({ ...item, style: { ...item.style, align: "left" } }, 2)!.left).toBeUndefined();
  });

  it("lets text on the right grow to the left up to its neighbour", () => {
    const parts = [laid("right", 250)];
    const item = paragraphObject(page("a", [...parts, span("Total", 200, 40, 2)]), parts, 1, 1);
    expect(linePlacement(item, 1)).toMatchObject({ left: -21, width: 51 });
  });

  it("keeps the breaks of centred lines", () => {
    const lines = [laid("center", 130), { ...laid("center", 120), bounds: { x: 120, y: 54, width: 50, height: 11 }, origin: [120, 64] as [number, number] }];
    expect(buildParagraph(lines).text).toBe("Título\nTítulo");
  });

  it("keeps a superscript in its line", () => {
    const parts = [span("m", 20, 40, 1), { ...span("2", 25, 35, 1), size: 5, script: "super" as const, origin: [25, 41] as [number, number] }];
    expect(buildParagraph(parts)).toMatchObject({ text: "m2" });
    expect(buildParagraph(parts).lines).toHaveLength(1);
  });

  it("counts a new alignment as a change", () => {
    const parts = [laid("center", 135)];
    const item = paragraphObject(page("a", parts), parts, 1, 1);
    expect(isTextEdited(item)).toBe(false);
    expect(isTextEdited({ ...item, style: { ...item.style, align: "left" } })).toBe(true);
  });
});
