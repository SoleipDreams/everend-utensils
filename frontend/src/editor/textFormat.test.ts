import { describe, expect, it } from "vitest";
import { isTextEdited, paragraphObject } from "./textEdits";
import { fontChoices, fontFamily, formatOf, formatRuns, objectChanges, styleChanges, textChanges } from "./textFormat";
import type { PdfPageDescriptor } from "./types";

const span = (text: string, x: number, extra = {}) => ({ text, bounds: { x, y: 40, width: text.length * 5, height: 11 }, origin: [x, 50] as [number, number], font: "ABCDEF+Calibri", font_xref: 3, size: 10, color: 0, flags: 0, paragraph_id: 1, ...extra });
const page: PdfPageDescriptor = {
  id: "a", kind: "source", source_index: 0, width: 300, height: 400, rotation: 0,
  text_blocks: [span("Total del ", 20), span("mes", 70), span("Otro", 20, { paragraph_id: 2, font: "ABCDEF+Calibri-Bold", font_xref: 4, flags: 16 }), span("raro", 20, { paragraph_id: 3, font: "Type3 (1 0 R)", font_xref: 9 })],
};
const object = () => paragraphObject(page, page.text_blocks!.slice(0, 2), 1, 1);
const runs = () => object().payload.runs as Parameters<typeof formatRuns>[0];

describe("format of the text", () => {
  it("recognizes the family behind the names that PDF files use", () => {
    expect(["ABCDEF+Calibri-BoldItalic", "ArialMT", "Arial-BoldMT", "TimesNewRomanPS-BoldItalicMT", "Verdana,Bold", ""].map(fontFamily)).toEqual(["Calibri", "Arial", "Arial", "TimesNewRoman", "Verdana", "Helvetica"]);
    expect(fontChoices(page)).toEqual({ page: ["Calibri"], common: ["Helvetica", "Times", "Courier"] });
  });

  it("changes only the chosen characters and uses the bold font of the page", () => {
    const next = formatRuns(runs(), 6, 9, { bold: true }, page);
    expect(next.map(({ text, font, font_xref, flags }) => [text, font, font_xref, flags])).toEqual([["Total ", "ABCDEF+Calibri", 3, 0], ["del", "ABCDEF+Calibri-Bold", 4, 16], [" ", "ABCDEF+Calibri", 3, 0], ["mes", "ABCDEF+Calibri", 3, 0]]);
    expect(formatOf(next, 6, 9)).toMatchObject({ bold: true, family: "Calibri" });
    expect(formatOf(next)).toMatchObject({ bold: false, size: 10 });
  });

  it("asks for a similar font when the page does not have that one", () => {
    expect(formatRuns(runs(), 0, 5, { italic: true }, page)[0]).toMatchObject({ font: "Calibri-Italic", font_xref: null, flags: 2 });
    expect(formatRuns(runs(), 0, 5, { family: "Times", bold: true }, page)[0]).toMatchObject({ font: "Times-Bold", font_xref: null, flags: 20 });
  });

  it("leaves the text as the original when a format is put and taken away", () => {
    const item = object();
    const bold = { ...item, ...objectChanges(item, { bold: true }, page) };
    expect(isTextEdited(bold)).toBe(true);
    expect(isTextEdited({ ...bold, ...objectChanges(bold, { bold: false }, page) })).toBe(false);
  });

  it("keeps a superscript smaller than its text", () => {
    const sized = formatRuns([{ text: "m", size: 12 }, { text: "2", size: 6, script: "super" }], 0, 2, { size: 24 });
    expect(sized.map((run) => run.size)).toEqual([24, 12]);
  });

  it("exports a change of the alignment alone, and forgets it when it comes back", () => {
    const item = object();
    expect(item.payload.original_align).toBe("left");
    const centred = { ...item, ...styleChanges(item, { align: "center" }) };
    expect(centred.payload).toMatchObject({ original_align: "left", original_text: "Total del mes" });
    expect(isTextEdited(centred)).toBe(true);
    expect(isTextEdited({ ...centred, ...styleChanges(centred, { align: "left" }) })).toBe(false);
  });

  it("makes the engine write the text when it would not notice the change", () => {
    const item = object();
    expect("original_text" in styleChanges(item, { opacity: 0.5 }).payload!).toBe(false);
    const renamed = runs().map((run) => ({ ...run, font: "Verdana" }));
    expect("original_text" in textChanges(item, "Total del mes", renamed).payload!).toBe(false);
    expect(textChanges(item, "Total", [{ ...runs()[0], text: "Total" }]).payload).toMatchObject({ original_text: "Total del mes" });
  });

  it("keeps the font names of added texts among the ones that exist", () => {
    const text = { ...object(), type: "text" as const, style: { font_name: "helv", font_size: 14 }, payload: { text: "Hola" } };
    expect(objectChanges(text, { bold: true }).style).toMatchObject({ font_name: "hebo" });
    expect(objectChanges(text, { family: "Times", italic: true }).style).toMatchObject({ font_name: "tiit" });
  });
});
