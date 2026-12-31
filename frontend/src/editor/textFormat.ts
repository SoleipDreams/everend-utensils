import { pdfFontName, sameRuns, type TextRun } from "./textEdits";
import type { PdfEditorObject, PdfPageDescriptor } from "./types";

/** What the person can change. Every one of these is written by the engine as it is chosen. */
export type FormatChange = { family?: string; size?: number; color?: number; bold?: boolean; italic?: boolean };
/** Format of a stretch of text. Null when it has several. */
export type TextFormat = { family: string | null; size: number | null; color: number | null; bold: boolean; italic: boolean };
export type Alignment = NonNullable<PdfEditorObject["style"]["align"]>;

const BOLD = 16;
const ITALIC = 2;
/** Serif and monospaced, which tell the engine what a missing font looked like. */
const SHAPE = 4 | 8;
/** Fonts that every PDF reader has, with the names that the engine knows. */
export const COMMON_FONTS = [{ family: "Helvetica", flags: 0, name: "helv" }, { family: "Times", flags: 4, name: "ti" }, { family: "Courier", flags: 8, name: "co" }] as const;
export const MIN_SIZE = 4;
export const MAX_SIZE = 400;

/** "ABCDEF+Calibri-BoldItalic" and "Calibri" are the same family. */
export function fontFamily(font = "") {
  const plain = font.replace(/^[A-Z]{6}\+/, "").replace(/(PSMT|PS|MT)(?=$|[-,])/, "");
  const family = plain.replace(/(?:[-, ](?:(?:semi|demi|extra)?bold|italic|oblique|regular|roman)+|(?:(?:bold|italic|oblique)+))(?:MT)?$/i, "");
  return family || plain || "Helvetica";
}

export function isBold(run: TextRun) { return Boolean((run.flags || 0) & BOLD) || /bold|black|heavy/i.test(run.font || ""); }
export function isItalic(run: TextRun) { return Boolean((run.flags || 0) & ITALIC) || /italic|oblique/i.test(run.font || ""); }

/** Letters drawn one by one have no font that can be chosen for another text. */
function isNamed(font: string) { return !/^Type3\b/.test(font); }

/** Fonts that the page already has. The engine can only reuse those. */
export function pageFonts(page: PdfPageDescriptor | undefined): TextRun[] {
  return (page?.text_blocks || []).filter((block) => block.font_xref && !block.locked_reason && isNamed(block.font));
}

export function fontChoices(page: PdfPageDescriptor | undefined) {
  const common = COMMON_FONTS.map(({ family }) => family as string);
  return { page: [...new Set(pageFonts(page).map((run) => fontFamily(run.font)))].filter((family) => !common.includes(family)).sort(), common };
}

function sameFont(run: TextRun, family: string, bold: boolean, italic: boolean) {
  return fontFamily(run.font) === family && isBold(run) === bold && isItalic(run) === italic;
}

/** The original font comes back when its format does, so that nothing is left changed. */
function withFont(run: TextRun, change: FormatChange, fonts: TextRun[], originals: TextRun[]): TextRun {
  const family = change.family ?? fontFamily(run.font);
  const bold = change.bold ?? isBold(run);
  const italic = change.italic ?? isItalic(run);
  if (sameFont(run, family, bold, italic)) return run;
  const own = originals.filter((item) => item.origin && run.origin && item.origin[0] === run.origin[0] && item.origin[1] === run.origin[1]);
  const known = [...own, ...fonts].find((item) => sameFont(item, family, bold, italic));
  if (known) return { ...run, font: known.font, font_xref: known.font_xref, flags: known.flags };
  const shape = COMMON_FONTS.find((item) => item.family === family)?.flags ?? ((run.flags || 0) & SHAPE);
  const style = `${bold ? "Bold" : ""}${italic ? "Italic" : ""}`;
  return { ...run, font: style ? `${family}-${style}` : family, font_xref: null, flags: shape | (bold ? BOLD : 0) | (italic ? ITALIC : 0) };
}

/** Change the characters between two positions, splitting the fragments at both ends. */
export function formatRuns(runs: TextRun[], from: number, to: number, change: FormatChange, page?: PdfPageDescriptor, originals: TextRun[] = []): TextRun[] {
  const fonts = pageFonts(page);
  const result: TextRun[] = [];
  const affected: TextRun[] = [];
  let offset = 0;
  for (const run of runs) {
    const cuts = [0, Math.min(run.text.length, Math.max(0, from - offset)), Math.min(run.text.length, Math.max(0, to - offset)), run.text.length];
    for (let part = 0; part < 3; part += 1) {
      const text = run.text.slice(cuts[part], cuts[part + 1]);
      if (!text) continue;
      const piece = { ...run, text };
      if (part === 1) affected.push(piece);
      result.push(piece);
    }
    offset += run.text.length;
  }
  const chosen = new Set(affected);
  const largest = Math.max(...affected.map((run) => run.size || 11));
  return joinSame(result.map((run) => {
    if (!chosen.has(run)) return run;
    const next = withFont(run, change, fonts, originals);
    return {
      ...next,
      ...(change.color === undefined ? {} : { color: change.color }),
      // A superscript stays smaller than the text it goes with.
      ...(change.size === undefined ? {} : { size: run.script ? Math.round(change.size * (run.size || 11) / largest * 100) / 100 : change.size }),
    };
  }));
}

/** Pieces that ended up alike are one fragment again. */
function joinSame(runs: TextRun[]) {
  const look = (run: TextRun) => JSON.stringify([run.font, run.font_xref, run.size, run.color, run.flags, run.origin, run.script]);
  return runs.reduce<TextRun[]>((result, run) => {
    const last = result[result.length - 1];
    if (last && look(last) === look(run)) result[result.length - 1] = { ...last, text: last.text + run.text };
    else result.push(run);
    return result;
  }, []);
}

/** Format of all the text, or of what is between two positions. */
export function formatOf(runs: TextRun[], from = 0, to = Infinity): TextFormat {
  let offset = 0;
  const inside = runs.filter((run) => {
    const start = offset;
    offset += run.text.length;
    return run.text && start < to && offset > from;
  });
  const visible = inside.filter((run) => run.text.trim());
  const used = visible.length ? visible : inside.length ? inside : runs.slice(0, 1);
  const common = <Value,>(read: (run: TextRun) => Value) => used.length && used.every((run) => read(run) === read(used[0])) ? read(used[0]) : null;
  return {
    family: common((run) => fontFamily(run.font)), size: common((run) => Math.round((run.size || 11) * 100) / 100), color: common((run) => run.color || 0),
    bold: used.length > 0 && used.every(isBold), italic: used.length > 0 && used.every(isItalic),
  };
}

export function hexColor(color: number) { return `#${color.toString(16).padStart(6, "0")}`; }

function originalRuns(object: PdfEditorObject) { return object.payload.original_runs as TextRun[] | undefined; }
function textOf(runs: TextRun[]) { return runs.map((run) => run.text).join(""); }

/** Same characters with the same look. The engine does not compare the names of the fonts. */
export function sameLook(left: TextRun[], right: TextRun[]) {
  const names = (runs: TextRun[]) => runs.flatMap((run) => Array.from(run.text, () => run.font || "")).join("|");
  return sameRuns(left, right) && names(left) === names(right);
}

/**
 * The engine leaves alone a paragraph whose text and fragments are the original ones, and does not look
 * at its opacity or the name of its fonts. Without `original_text` it always writes it.
 */
function settled(object: PdfEditorObject): Pick<PdfEditorObject, "style" | "payload"> {
  const originals = originalRuns(object);
  if (!originals) return { style: object.style, payload: object.payload };
  const { original_text: _original, ...payload } = object.payload;
  const runs = (payload.runs as TextRun[] | undefined) || originals;
  const unseen = (object.style.opacity ?? 1) !== 1 || (sameRuns(runs, originals) && !sameLook(runs, originals));
  return { style: object.style, payload: unseen ? payload : { ...payload, original_text: textOf(originals) } };
}

/** Alignment, opacity and other properties of the whole object. */
export function styleChanges(object: PdfEditorObject, style: Partial<PdfEditorObject["style"]>): Partial<PdfEditorObject> {
  if (object.type !== "edit_text") return { style: { ...object.style, ...style } };
  return settled({ ...object, style: { ...object.style, ...style }, payload: { original_align: object.style.align || "left", ...object.payload } });
}

/** New text or fragments. The general style describes the first fragment, as when the paragraph was opened. */
export function textChanges(object: PdfEditorObject, text: string, runs: TextRun[]): Partial<PdfEditorObject> {
  const before = (object.payload.runs as TextRun[] | undefined)?.[0];
  const first = runs[0];
  const restyled = before && first && !sameLook([{ ...before, text: "a" }], [{ ...first, text: "a" }]);
  const style = restyled ? { ...object.style, color: hexColor(first.color || 0), font_size: first.size, font_name: pdfFontName(first.font || "", first.flags || 0) } : object.style;
  return settled({ ...object, style, payload: { ...object.payload, text, runs } });
}

function commonFont(family: string, bold: boolean, italic: boolean) {
  const flags = COMMON_FONTS.find((item) => item.family === family)?.flags ?? 0;
  return pdfFontName(family, flags | (bold ? BOLD : 0) | (italic ? ITALIC : 0));
}

/** Added texts have one style for all their characters. */
function addedFont(object: PdfEditorObject): TextRun {
  const name = object.style.font_name || "helv";
  const common = COMMON_FONTS.find((item) => name.startsWith(item.name)) || COMMON_FONTS[0];
  const flags = (/bo|bi$/.test(name) ? BOLD : 0) | (/it$|bi$/.test(name) ? ITALIC : 0);
  return { text: "a", font: common.family, flags: common.flags | flags, size: object.style.font_size || 14, color: parseInt((object.style.color || "#172033").slice(1), 16) || 0 };
}

export function objectFormat(object: PdfEditorObject): TextFormat {
  const runs = object.type === "edit_text" ? (object.payload.runs as TextRun[] | undefined) || [] : [addedFont(object)];
  return formatOf(runs);
}

export function objectChanges(object: PdfEditorObject, change: FormatChange, page?: PdfPageDescriptor): Partial<PdfEditorObject> {
  if (object.type === "edit_text") {
    const runs = (object.payload.runs as TextRun[] | undefined) || [];
    const text = textOf(runs);
    return textChanges(object, text, formatRuns(runs, 0, text.length, change, page, originalRuns(object)));
  }
  const now = addedFont(object);
  return { style: {
    ...object.style,
    ...(change.color === undefined ? {} : { color: hexColor(change.color) }),
    ...(change.size === undefined ? {} : { font_size: change.size }),
    ...(change.family === undefined && change.bold === undefined && change.italic === undefined ? {}
      : { font_name: commonFont(change.family ?? now.font!, change.bold ?? isBold(now), change.italic ?? isItalic(now)) }),
  } };
}
