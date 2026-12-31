import { unionBounds } from "./geometry";
import { createObject, type EditorMutation } from "./store";
import { groupTextLines, paragraphAlignment, type PdfTextSpan } from "./textLayout";
import type { PdfBounds, PdfEditorDocument, PdfEditorObject, PdfPageDescriptor } from "./types";

export type TextRun = { text: string; font?: string; font_xref?: number | null; size?: number; color?: number; flags?: number; bounds?: PdfBounds; origin?: [number, number]; ascender?: number | null; descender?: number | null; script?: "super" | "sub" };
/** A match is either in a paragraph of the PDF or in a text object added by the user. */
export type TextMatch = { pageId: string; paragraphId?: number; objectId?: string; start: number; end: number; rects: PdfBounds[]; before?: string; found?: string; after?: string; locked?: boolean };
export type FindOptions = { matchCase?: boolean; wholeWord?: boolean };
/** Lines and boxes drawn on a page, when they are known. */
export type DrawingsOf = (page: PdfPageDescriptor) => PdfBounds[] | undefined;
/** A fragment of a paragraph that remembers its line. Separators join lines and belong to none. */
type LineRun = TextRun & { line: number; separator?: boolean };

export function pdfFontName(font: string, flags: number) {
  const bold = Boolean(flags & 16) || /bold/i.test(font);
  const italic = Boolean(flags & 2) || /italic|oblique/i.test(font);
  const family = (flags & 8) || /courier|mono/i.test(font) ? "cour" : (flags & 4) || /times|serif/i.test(font) ? "ti" : "helv";
  if (family === "ti") return bold ? (italic ? "tibi" : "tibo") : (italic ? "tiit" : "tiro");
  if (family === "cour") return bold ? (italic ? "cobi" : "cobo") : (italic ? "coit" : "cour");
  return bold ? (italic ? "hebi" : "hebo") : (italic ? "heit" : "helv");
}

export function paragraphIdOf(block: PdfTextSpan, index: number) { return block.paragraph_id ?? -(index + 2); }

const LIST_MARKER = /^\s*(?:\d{1,3}[.)]|[a-z]\)|[-–—•·▪●○*])\s/i;

/**
 * Lines that were written apart, like an address or a list, as opposed to one text that wraps.
 * A line that wraps has no room for the first word of the next one.
 */
export function independentBreaks(lines: PdfTextSpan[][]): boolean[] {
  // The areas of slanted lines overlap, so they do not tell where each one ends.
  if (lines[0]?.[0]?.rotation) return lines.slice(1).map(() => false);
  // Centred lines and those on the right are cut on purpose.
  if (["center", "right"].includes(paragraphAlignment(lines.flat()))) return lines.slice(1).map(() => true);
  const right = (line: PdfTextSpan[]) => Math.max(...line.map((part) => part.bounds.x + part.bounds.width));
  const edge = Math.max(...lines.map(right));
  const size = Math.max(...lines.flat().map((part) => part.size));
  const roomy = lines.slice(1).map((line, index) => {
    const [first] = line;
    const word = first.text.trim().split(/\s/)[0];
    return edge - right(lines[index]) > first.bounds.width * word.length / Math.max(1, first.text.trim().length) + 1.5 * size;
  });
  const count = roomy.filter(Boolean).length;
  const narrow = edge - Math.min(...lines.flat().map((part) => part.bounds.x)) < 20 * size;
  // The longest line never has room, so the others decide for it.
  const all = count > 0 && (narrow ? count * 2 >= roomy.length : count * 2 > roomy.length);
  return lines.slice(1).map((line, index) => all || roomy[index] || LIST_MARKER.test(line.map((part) => part.text).join("")));
}

function partRun(part: PdfTextSpan): TextRun {
  return { text: part.text, font: part.font, font_xref: part.font_xref, size: part.size, color: part.color, flags: part.flags || 0, bounds: part.bounds, origin: part.origin, ascender: part.ascender, descender: part.descender, ...(part.script ? { script: part.script } : {}) };
}

/** Fragments of all lines, using the edited text of the lines that were edited on their own. */
function lineRuns(lines: PdfTextSpan[][], edits?: Map<number, PdfEditorObject>): LineRun[] {
  const breaks = independentBreaks(lines);
  const result: LineRun[] = [];
  let previous = "";
  lines.forEach((parts, line) => {
    const edit = edits?.get(line);
    const runs = edit ? placedRuns(edit) : parts.map(partRun);
    const text = runs.map((run) => run.text).join("");
    if (line > 0) {
      const separator = breaks[line - 1] ? "\n" : /\s$/.test(previous) || /^\s/.test(text) || /\S-$/.test(previous) ? "" : " ";
      if (separator) result.push({ ...(runs[0] || partRun(parts[0])), text: separator, bounds: undefined, line, separator: true });
    }
    result.push(...runs.map((run) => ({ ...run, line })));
    previous = text;
  });
  return result;
}

/** Separators become the start of the next fragment, which keeps one fragment per font. */
function joinRuns(items: LineRun[]): TextRun[] {
  const result: TextRun[] = [];
  let pending = "";
  for (const { line: _line, separator, ...run } of items) {
    if (separator) { pending += run.text; continue; }
    result.push({ ...run, text: pending + run.text });
    pending = "";
  }
  return result;
}

/** Join the fragments of a paragraph into flowing text that keeps the font of each part. */
export function buildParagraph(parts: PdfTextSpan[]) {
  const lines = groupTextLines(parts);
  const runs = joinRuns(lineRuns(lines));
  const ordered = lines.flat();
  return { text: runs.map((run) => run.text).join(""), runs, parts: ordered, lines, bounds: unionBounds(ordered.map((part) => part.bounds)) };
}

/** Free space around a paragraph, so a slightly longer text neither wraps nor overflows on export. */
function editableBounds(page: PdfPageDescriptor, parts: PdfTextSpan[], paragraph: ReturnType<typeof buildParagraph>, drawings: PdfBounds[] = []): PdfBounds {
  const { bounds, lines } = paragraph;
  const own = new Set(parts);
  const others = [...(page.text_blocks || []).filter((block) => !own.has(block)), ...(page.image_blocks || [])].map((block) => block.bounds).concat(drawings);
  const right = bounds.x + bounds.width;
  const bottom = bounds.y + bounds.height;
  const rightLimit = Math.min(page.width - Math.min(24, bounds.x), ...others.filter((other) => other.y < bottom && bounds.y < other.y + other.height && other.x >= right - 1).map((other) => other.x - 4));
  const align = paragraphAlignment(parts);
  // Lines of a paragraph would break somewhere else in a much wider box.
  const extra = align === "center" || align === "right" ? 0 : lines.length === 1 ? Infinity : align === "justify" ? 0 : bounds.width * 0.02;
  const width = Math.max(bounds.width, Math.min(rightLimit - bounds.x, bounds.width + extra));
  const bottomLimit = Math.min(page.height - 18, ...others.filter((other) => other.x < bounds.x + width && bounds.x < other.x + other.width && other.y >= bottom - 1).map((other) => other.y - 2));
  const height = Math.max(bounds.height, Math.min(bottomLimit - bounds.y, bounds.height + 2.6 * lines[0][0].size));
  return { ...bounds, width, height };
}

/**
 * Centred text grows to both sides, and text aligned to the right grows to the left. The box keeps its place,
 * because a box that starts somewhere else counts as moved text, and the engine makes it grow in the same way.
 */
function roomBeside(page: PdfPageDescriptor, parts: PdfTextSpan[], { bounds, lines }: ReturnType<typeof buildParagraph>, drawings: PdfBounds[] = []): { left: number; right: number } | undefined {
  const align = paragraphAlignment(parts);
  if (align !== "center" && align !== "right") return undefined;
  const right = bounds.x + bounds.width;
  const own = new Set(parts);
  const beside = [...(page.text_blocks || []).filter((block) => !own.has(block)), ...(page.image_blocks || [])].map((block) => block.bounds).concat(drawings)
    .filter((other) => other.y < bounds.y + bounds.height && bounds.y < other.y + other.height);
  const margin = Math.min(24, bounds.x, Math.max(0, page.width - right));
  const freeLeft = Math.max(0, bounds.x - Math.max(margin, ...beside.filter((other) => other.x + other.width <= bounds.x + 1).map((other) => other.x + other.width + 4)));
  if (align === "right") return { left: freeLeft, right: 0 };
  const freeRight = Math.max(0, Math.min(page.width - margin, ...beside.filter((other) => other.x >= right - 1).map((other) => other.x - 4)) - right);
  const both = Math.min(freeLeft, freeRight, lines.length > 1 ? bounds.width * 0.01 : Infinity);
  return { left: both, right: both };
}

export function paragraphObject(page: PdfPageDescriptor, parts: PdfTextSpan[], paragraphId: number, zIndex: number, drawings?: PdfBounds[]): PdfEditorObject {
  const paragraph = buildParagraph(parts);
  const first = paragraph.parts[0];
  return createObject(page.id, "edit_text", zIndex, {
    bounds: editableBounds(page, parts, paragraph, drawings),
    payload: {
      text: paragraph.text, original_text: paragraph.text, runs: paragraph.runs, original_runs: paragraph.runs,
      original_bounds: paragraph.parts.map((part) => part.bounds), original_origin: parts.length === 1 ? first.origin : undefined, paragraph_id: paragraphId,
      original_align: paragraphAlignment(parts), room: roomBeside(page, parts, paragraph, drawings),
    },
    style: { color: `#${first.color.toString(16).padStart(6, "0")}`, fill: "#ffffff", opacity: 1, font_size: first.size, font_name: pdfFontName(first.font, first.flags || 0), align: paragraphAlignment(parts) },
  });
}

export type TextPlacement = { lineHeight?: string; position?: "relative"; top?: number; left?: number; width?: number };

/** Line spacing and vertical offset that put the edited text on its original baselines, as the export does. */
export function linePlacement(item: PdfEditorObject, zoom: number): TextPlacement {
  const originals = ((item.payload.original_runs as TextRun[] | undefined) || []).filter((run) => run.origin && run.text.trim() && !run.script);
  const originalBounds = item.payload.original_bounds as PdfBounds[] | undefined;
  if (!originals.length || !originalBounds?.length) return {};
  const baselines: Array<{ y: number; run: TextRun }> = [];
  for (const run of [...originals].sort((left, right) => left.origin![1] - right.origin![1])) {
    const last = baselines[baselines.length - 1];
    const size = run.size || 11;
    if (!last || run.origin![1] - last.y >= 0.5 * Math.max(size, last.run.size || 11)) baselines.push({ y: run.origin![1], run });
    else if (size > (last.run.size || 11)) baselines[baselines.length - 1] = { y: run.origin![1], run };
  }
  const largest = (runs: TextRun[]) => Math.max(...runs.map((run) => run.size || 11));
  const current = item.payload.runs as TextRun[] | undefined;
  const scale = current?.length ? largest(current) / largest(originals) : 1;
  const { y, run } = baselines[0];
  const size = (run.size || 11) * scale;
  const height = baselines.length > 1 ? (baselines[baselines.length - 1].y - y) / (baselines.length - 1) * scale : size * 1.1;
  const ascender = (run.ascender ?? 0.905) * size;
  const descender = (run.descender ?? -0.212) * size;
  const natural = (height - ascender + descender) / 2 + ascender;
  const room = item.payload.original_align === item.style.align ? item.payload.room as { left: number; right: number } | undefined : undefined;
  const sides = room && Math.abs(item.bounds.width - unionBounds(originalBounds).width) < 1 ? { left: -room.left * zoom, width: (item.bounds.width + room.left + room.right) * zoom } : {};
  return { lineHeight: `${height * zoom}px`, position: "relative", top: (y - unionBounds(originalBounds).y - natural) * zoom, ...sides };
}

/** Same characters with the same style, however they are split in fragments. */
export function sameRuns(first: unknown, second: unknown) {
  const [left, right] = [runStyles(first), runStyles(second)];
  return left.length === right.length && left.every((value, index) => value === right[index]);
}

function runStyles(runs: unknown) {
  return Array.isArray(runs) ? (runs as TextRun[]).flatMap((run) => Array.from(run.text || "", (character) => `${character}|${run.font_xref}|${run.size}|${run.color}|${run.flags}`)) : [];
}

/** Mirrors the export rule: a paragraph that was only selected keeps its original rendering. */
export function isTextEdited(item: PdfEditorObject): boolean {
  const { text, original_text: original, runs, original_runs: originalRuns } = item.payload;
  if (text !== original) return true;
  const { align } = item.style;
  if (item.payload.original_align && align && align !== item.payload.original_align) return true;
  if (!originalRuns) return false;
  const originalBounds = item.payload.original_bounds as PdfBounds[] | undefined;
  if (originalBounds?.length) {
    const start = unionBounds(originalBounds);
    if (Math.hypot(start.x - item.bounds.x, start.y - item.bounds.y) > 0.75) return true;
  }
  if (runs === originalRuns) return false;
  return !sameRuns(runs, originalRuns);
}

/** Letters whose accent is often left out when typing. In other scripts, such as Korean, the parts of a letter are not accents. */
const ACCENTED = /[\p{Script=Latin}\p{Script=Greek}Ёё]/u;
const MARK = /\p{M}/u;
/** Fonts such as Arial draw the hyphen and the optional hyphen alike, and the text of the PDF brings the second one. */
const HYPHEN = /[\u00ad\u2010\u2011]/;
const foldedLetters = new Map<string, [string, string]>();

/** A letter as it was written and without its accent, one character each so that positions stay valid. */
function foldLetter(letter: string): [string, string] {
  let folded = foldedLetters.get(letter);
  if (!folded) {
    folded = /\s/.test(letter) ? [" ", " "] : HYPHEN.test(letter) ? ["-", "-"] : [letter.charAt(0), ACCENTED.test(letter) ? letter.normalize("NFD").charAt(0) : letter.charAt(0)];
    foldedLetters.set(letter, folded);
  }
  return folded;
}

/** Text prepared for searching. `starts` is only needed when an accent is stored apart from its letter. */
function fold(value: string, matchCase = false) {
  const lower = (letter: string) => matchCase ? letter : letter.toLowerCase().charAt(0);
  let exact = "";
  let plain = "";
  let starts: number[] | undefined;
  const joined = MARK.test(value) ? [...value.matchAll(/(?:\P{M}|^)\p{M}*/gu)] : undefined;
  const add = (letter: string) => { const [written, bare] = foldLetter(letter); exact += lower(written); plain += lower(bare); };
  if (joined) {
    starts = [];
    for (const match of joined) {
      const letter = match[0].normalize("NFC");
      // Marks without a joined form, and characters of two units, keep one position for each unit.
      const units = MARK.test(letter) || letter.length > 1 ? match[0] : letter;
      for (let index = 0; index < units.length; index += 1) { add(units.charAt(index)); starts.push(match.index! + index); }
    }
    starts.push(value.length);
  } else for (let index = 0; index < value.length; index += 1) add(value.charAt(index));
  return { exact, plain, starts };
}

const WORD_BEFORE = /[\p{L}\p{M}\p{N}_]$/u;
const WORD_AFTER = /^[\p{L}\p{M}\p{N}_]/u;

/** Two characters around the match are enough for the letters that take two positions. */
function isWholeWord(text: string, start: number, end: number) {
  return !WORD_BEFORE.test(text.slice(Math.max(0, start - 2), start)) && !WORD_AFTER.test(text.slice(end, end + 2));
}

let measuring: CanvasRenderingContext2D | null | undefined;

/** Width in points measured with a similar font, because letters differ in width. */
function textWidth(run: TextRun, text: string) {
  if (measuring === undefined) measuring = typeof window === "undefined" ? null : window.document.createElement("canvas").getContext("2d");
  const size = run.size || 11;
  if (!measuring) return text.length * size * 0.5;
  const name = pdfFontName(run.font || "", run.flags || 0);
  const family = name.startsWith("ti") ? "Times New Roman, serif" : name.startsWith("co") ? "Courier New, monospace" : "Arial, sans-serif";
  const bold = /^(hebo|hebi|tibo|tibi|cobo|cobi)$/.test(name) ? "bold " : "";
  measuring.font = `${/^(heit|hebi|tiit|tibi|coit|cobi)$/.test(name) ? "italic " : ""}${bold}100px ${family}`;
  return measuring.measureText(text).width * size / 100;
}

function widthShare(run: TextRun, text: string, index: number) {
  if (index <= 0) return 0;
  if (index >= text.length) return 1;
  const total = textWidth(run, text);
  return total ? textWidth(run, text.slice(0, index)) / total : index / text.length;
}

/** Fragments of an edited text. Old drafts only have the text. */
function storedRuns(edit: PdfEditorObject): TextRun[] {
  const text = String(edit.payload.text || "");
  const runs = edit.payload.runs as TextRun[] | undefined;
  return runs && runs.map((run) => run.text).join("") === text ? runs : [{ text, size: edit.style.font_size, font: edit.style.font_name }];
}

/** Fragments of an edited line with the place where they are drawn now. */
function placedRuns(edit: PdfEditorObject): TextRun[] {
  const height = unionBounds(edit.payload.original_bounds as PdfBounds[]).height;
  let x = edit.bounds.x;
  return storedRuns(edit).map((run) => {
    const width = textWidth(run, run.text);
    x += width;
    return { ...run, bounds: { x: x - width, y: edit.bounds.y, width, height } };
  });
}

function matchRects(runs: TextRun[], start: number, end: number, fallback: PdfBounds): PdfBounds[] {
  const rects: PdfBounds[] = [];
  let offset = 0;
  for (const run of runs) {
    const length = run.text.length;
    const from = Math.max(start, offset) - offset;
    const to = Math.min(end, offset + length) - offset;
    if (run.bounds && from < to) {
      const lead = run.bounds && length > 1 && /^\s/.test(run.text) ? 1 : 0;
      const visible = run.text.slice(lead);
      const left = widthShare(run, visible, from - lead) * run.bounds.width;
      const right = widthShare(run, visible, to - lead) * run.bounds.width;
      rects.push({ ...run.bounds, x: run.bounds.x + left, width: Math.max(2, right - left) });
    }
    offset += length;
  }
  return rects.length ? rects : [fallback];
}

/** Text that the engine cannot rewrite, so changing it would stop the whole export. */
export function isLockedText(page: PdfPageDescriptor, paragraphId: number) {
  return (page.text_blocks || []).some((block, index) => Boolean(block.locked_reason) && paragraphIdOf(block, index) === paragraphId);
}

function paragraphsOf(page: PdfPageDescriptor) {
  const paragraphs = new Map<number, PdfTextSpan[]>();
  (page.text_blocks || []).forEach((block, index) => {
    const id = paragraphIdOf(block, index);
    const parts = paragraphs.get(id);
    if (parts) parts.push(block); else paragraphs.set(id, [block]);
  });
  return paragraphs;
}

/** A paragraph is edited either as a whole or line by line. Line edits store the number of their line. */
export function paragraphEdits(objects: PdfEditorObject[], pageId: string, paragraphId: number) {
  const edits = objects.filter((item) => item.type === "edit_text" && item.page_id === pageId && item.payload.paragraph_id === paragraphId);
  return {
    whole: edits.find((item) => item.payload.line === undefined),
    lines: new Map(edits.filter((item) => item.payload.line !== undefined).map((item) => [Number(item.payload.line), item])),
  };
}

/**
 * Where a text is found. Matches do not overlap. Letters typed without an accent also find the accented ones,
 * as in "ano" and "año". A letter typed with its accent only finds itself, so "año" does not change "ano".
 */
export function findInText(text: string, query: string, options: FindOptions = {}): Array<[number, number]> {
  const needle = fold(query, options.matchCase);
  const haystack = fold(text, options.matchCase);
  const found: Array<[number, number]> = [];
  if (!needle.plain.trim()) return found;
  const accents = needle.exact !== needle.plain;
  const place = (index: number) => haystack.starts ? haystack.starts[index] : index;
  for (let index = haystack.plain.indexOf(needle.plain); index >= 0;) {
    const last = index + needle.plain.length;
    const [start, end] = [place(index), place(last)];
    const accepted = (!accents || sameAccents(needle, haystack.exact, index)) && (!options.wholeWord || isWholeWord(text, start, end));
    if (accepted) found.push([start, end]);
    index = haystack.plain.indexOf(needle.plain, accepted ? last : index + 1);
  }
  return found;
}

function sameAccents(needle: { exact: string; plain: string }, haystack: string, start: number) {
  for (let index = 0; index < needle.exact.length; index += 1) if (needle.exact[index] !== needle.plain[index] && haystack[start + index] !== needle.exact[index]) return false;
  return true;
}

export function findInDocument(document: PdfEditorDocument, query: string, options: FindOptions = {}): TextMatch[] {
  if (!query.trim()) return [];
  const objects = new Map<string, PdfEditorObject[]>();
  for (const item of document.objects) if (["edit_text", "text", "stamp"].includes(item.type)) objects.set(item.page_id, [...(objects.get(item.page_id) || []), item]);
  const matches: TextMatch[] = [];
  const search = (text: string, found: (start: number, end: number) => TextMatch) => {
    for (const [start, end] of findInText(text, query, options)) matches.push({ ...found(start, end), before: text.slice(Math.max(0, start - 24), start), found: text.slice(start, end), after: text.slice(end, end + 24) });
  };
  for (const page of document.pages) {
    const pageObjects = objects.get(page.id) || [];
    for (const [paragraphId, parts] of paragraphsOf(page)) {
      const { whole, lines } = paragraphEdits(pageObjects, page.id, paragraphId);
      const bounds = unionBounds(parts.map((part) => part.bounds));
      const locked = parts.some((part) => part.locked_reason) || undefined;
      if (whole && isTextEdited(whole)) {
        // Positions inside a reflowed text are only known to the browser, so its paragraph is marked.
        search(String(whole.payload.text || ""), (start, end) => ({ pageId: page.id, paragraphId, start, end, rects: [{ ...bounds, x: whole.bounds.x, y: whole.bounds.y }] }));
      } else {
        const runs = lineRuns(groupTextLines(parts), lines);
        search(runs.map((run) => run.text).join(""), (start, end) => ({ pageId: page.id, paragraphId, start, end, rects: matchRects(runs, start, end, bounds), ...(locked ? { locked } : {}) }));
      }
    }
    for (const item of pageObjects) {
      if (item.type !== "edit_text") search(String(item.payload.text || ""), (start, end) => ({ pageId: page.id, objectId: item.id, start, end, rects: [item.bounds] }));
    }
  }
  return matches;
}

/** The replacement takes the style of the first replaced character. */
export function replaceInRuns<Run extends TextRun>(runs: Run[], start: number, end: number, replacement: string): Run[] {
  const result: Run[] = [];
  let offset = 0;
  let inserted = false;
  for (const run of runs) {
    const from = Math.max(0, Math.min(run.text.length, start - offset));
    const to = Math.max(0, Math.min(run.text.length, end - offset));
    let text = run.text;
    if (from < to) {
      text = run.text.slice(0, from) + (inserted ? "" : replacement) + run.text.slice(to);
      inserted = true;
    }
    if (text) result.push({ ...run, text });
    offset += run.text.length;
  }
  return result;
}

function withRuns(object: PdfEditorObject, runs: TextRun[]): PdfEditorObject {
  return { ...object, payload: { ...object.payload, runs, text: runs.map((run) => run.text).join("") } };
}

function saveObject(object: PdfEditorObject, existing?: PdfEditorObject): EditorMutation {
  return existing ? { type: "update-object", id: existing.id, changes: { payload: object.payload } } : { type: "add-object", object };
}

/** Same rule as the edits made by an AI: a changed line stays alone while it does not run into anything. */
function lineFits(page: PdfPageDescriptor, parts: PdfTextSpan[], line: PdfTextSpan[], runs: TextRun[], drawings: PdfBounds[] = []) {
  if (!runs.map((run) => run.text).join("").trim()) return false;
  const bounds = unionBounds(line.map((part) => part.bounds));
  const edge = Math.max(...parts.map((part) => part.bounds.x + part.bounds.width));
  const growth = runs.reduce((total, run) => total + textWidth(run, run.text), 0) - line.reduce((total, part) => total + textWidth(part, part.text), 0);
  const own = new Set(parts);
  const right = bounds.x + bounds.width;
  const limit = Math.min(page.width - Math.min(24, bounds.x), ...(page.text_blocks || []).filter((block) => !own.has(block)).map((block) => block.bounds).concat(drawings).filter((other) => other.x >= right && other.y < bounds.y + bounds.height && bounds.y < other.y + other.height).map((other) => other.x - 4));
  // The limit leaves 2% for the real font, which may be wider than the one measured here.
  return right + growth <= Math.min(edge + 2 * Math.max(...line.map((part) => part.size)), limit - 0.02 * bounds.width);
}

/** Edit a paragraph as a whole, taking over the lines that were edited on their own. */
export function wholeParagraphEdit(document: PdfEditorDocument, page: PdfPageDescriptor, paragraphId: number, zIndex: number, drawings?: PdfBounds[]): { object: PdfEditorObject; mutation: EditorMutation } {
  const parts = paragraphsOf(page).get(paragraphId) || [];
  const { lines } = paragraphEdits(document.objects, page.id, paragraphId);
  const object = paragraphObject(page, parts, paragraphId, zIndex, drawings);
  if (!lines.size) return { object, mutation: { type: "add-object", object } };
  const merged = withRuns(object, joinRuns(lineRuns(groupTextLines(parts), lines)).map(({ bounds: _bounds, ...run }) => run));
  return { object: merged, mutation: { type: "batch", mutations: [{ type: "remove-objects", ids: [...lines.values()].map((item) => item.id) }, { type: "add-object", object: merged }] } };
}

/** One mutation for any number of matches, so a "replace all" is undone in a single step. */
export function replaceMatches(document: PdfEditorDocument, matches: TextMatch[], replacement: string, drawingsOf?: DrawingsOf): EditorMutation {
  const groups = new Map<string, TextMatch[]>();
  for (const match of matches) {
    const key = `${match.pageId}:${match.objectId ?? match.paragraphId}`;
    groups.set(key, [...(groups.get(key) || []), match]);
  }
  let zIndex = document.objects.reduce((highest, item) => Math.max(highest, item.z_index), 0);
  const mutations: EditorMutation[] = [];
  for (const group of groups.values()) {
    const { pageId, paragraphId, objectId } = group[0];
    const page = document.pages.find((item) => item.id === pageId);
    if (!page) continue;
    const replaceIn = <Run extends TextRun>(runs: Run[]) => [...group].sort((left, right) => right.start - left.start).reduce((current, match) => replaceInRuns(current, match.start, match.end, replacement), runs);
    if (paragraphId === undefined) {
      const item = document.objects.find((candidate) => candidate.id === objectId);
      if (item) mutations.push({ type: "update-object", id: item.id, changes: { payload: { ...item.payload, text: replaceIn([{ text: String(item.payload.text || "") }]).map((run) => run.text).join("") } } });
      continue;
    }
    const { whole, lines: edits } = paragraphEdits(document.objects, pageId, paragraphId);
    if (whole && isTextEdited(whole)) {
      mutations.push(saveObject(withRuns(whole, replaceIn(storedRuns(whole))), whole));
      continue;
    }
    // A paragraph that was only selected does not prevent editing a single line.
    if (whole) mutations.push({ type: "remove-objects", ids: [whole.id] });
    const parts = paragraphsOf(page).get(paragraphId) || [];
    const drawings = drawingsOf?.(page);
    const lines = groupTextLines(parts);
    const before = lineRuns(lines, edits);
    const after = replaceIn(before);
    const ofLine = (runs: LineRun[], line: number) => joinRuns(runs.filter((run) => run.line === line && !run.separator));
    const textOf = (runs: TextRun[]) => runs.map((run) => run.text).join("");
    const separators = (runs: LineRun[]) => runs.filter((run) => run.separator).map((run) => `${run.line}${run.text}`).join("|");
    const changed = lines.map((_, line) => line).filter((line) => textOf(ofLine(before, line)) !== textOf(ofLine(after, line)));
    if (lines.length > 1 && separators(before) === separators(after) && changed.every((line) => lineFits(page, parts, lines[line], ofLine(after, line), drawings))) {
      for (const line of changed) {
        const existing = edits.get(line);
        const object = existing || paragraphObject(page, lines[line], paragraphId, ++zIndex, drawings);
        mutations.push(saveObject(withRuns({ ...object, payload: { ...object.payload, line } }, ofLine(after, line)), existing));
      }
    } else {
      if (edits.size) mutations.push({ type: "remove-objects", ids: [...edits.values()].map((item) => item.id) });
      mutations.push(saveObject(withRuns(paragraphObject(page, parts, paragraphId, ++zIndex, drawings), joinRuns(after))));
    }
  }
  return { type: "batch", mutations };
}

/** Rectangles of the text lines crossed by a drag. A single line is cut to the dragged width. */
export function markedLines(page: PdfPageDescriptor, area: PdfBounds): PdfBounds[] {
  const lines = groupTextLines(page.text_blocks || []).flatMap((line) => {
    // Columns share a baseline, so only the fragments below the drag count.
    const touched = line.filter((part) => part.bounds.x < area.x + area.width && area.x < part.bounds.x + part.bounds.width && part.bounds.y < area.y + area.height && area.y < part.bounds.y + part.bounds.height);
    return touched.length ? [unionBounds(touched.map((part) => part.bounds))] : [];
  });
  if (lines.length !== 1) return lines;
  const [line] = lines;
  const x = Math.max(line.x, area.x);
  return [{ ...line, x, width: Math.max(1, Math.min(line.x + line.width, area.x + area.width) - x) }];
}

export function matchKey(match: TextMatch) { return `${match.pageId}|${match.objectId ?? match.paragraphId}|${match.start}`; }

/** Keys of the skipped matches after replacing others, which move the text that follows them. */
export function keysAfterReplace(skipped: TextMatch[], replaced: TextMatch[], length: number): string[] {
  const target = (match: TextMatch) => `${match.pageId}|${match.objectId ?? match.paragraphId}`;
  return skipped.map((match) => matchKey({ ...match, start: match.start + replaced.filter((item) => target(item) === target(match) && item.start < match.start).reduce((total, item) => total + length - (item.end - item.start), 0) }));
}

/** Paragraphs in the order of the document, which Tab follows from one page to the next. */
export function neighborParagraph(document: PdfEditorDocument, pageId: string, paragraphId: number, direction: 1 | -1): { page: PdfPageDescriptor; id: number } | undefined {
  let pageIndex = document.pages.findIndex((page) => page.id === pageId);
  let ids = document.pages[pageIndex] ? [...paragraphsOf(document.pages[pageIndex]).keys()] : [];
  let position = ids.indexOf(paragraphId);
  while (document.pages[pageIndex]) {
    position += direction;
    if (position < 0 || position >= ids.length) {
      pageIndex += direction;
      if (!document.pages[pageIndex]) return undefined;
      ids = [...paragraphsOf(document.pages[pageIndex]).keys()];
      position = direction > 0 ? -1 : ids.length;
      continue;
    }
    const page = document.pages[pageIndex];
    if (!isLockedText(page, ids[position]) && !paragraphEdits(document.objects, page.id, ids[position]).whole?.locked) return { page, id: ids[position] };
  }
  return undefined;
}
