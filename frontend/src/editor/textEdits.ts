import { unionBounds } from "./geometry";
import { createObject, type EditorMutation } from "./store";
import { groupTextLines, paragraphAlignment, type PdfTextSpan } from "./textLayout";
import type { PdfBounds, PdfEditorDocument, PdfEditorObject, PdfPageDescriptor } from "./types";

export type TextRun = { text: string; font?: string; font_xref?: number | null; size?: number; color?: number; flags?: number; bounds?: PdfBounds; origin?: [number, number]; ascender?: number | null; descender?: number | null };
export type TextMatch = { pageId: string; paragraphId: number; objectId?: string; start: number; end: number; rects: PdfBounds[] };

export function pdfFontName(font: string, flags: number) {
  const bold = Boolean(flags & 16) || /bold/i.test(font);
  const italic = Boolean(flags & 2) || /italic|oblique/i.test(font);
  const family = (flags & 8) || /courier|mono/i.test(font) ? "cour" : (flags & 4) || /times|serif/i.test(font) ? "ti" : "helv";
  if (family === "ti") return bold ? (italic ? "tibi" : "tibo") : (italic ? "tiit" : "tiro");
  if (family === "cour") return bold ? (italic ? "cobi" : "cobo") : (italic ? "coit" : "cour");
  return bold ? (italic ? "hebi" : "hebo") : (italic ? "heit" : "helv");
}

export function paragraphIdOf(block: PdfTextSpan, index: number) { return block.paragraph_id ?? -(index + 2); }

/** Join the fragments of a paragraph into flowing text that keeps the font of each part. */
export function buildParagraph(parts: PdfTextSpan[]) {
  const lines = groupTextLines(parts);
  const ordered = lines.flat();
  let text = "";
  const runs = lines.flatMap((line, lineIndex) => line.map((part, partIndex) => {
    const lineBreak = lineIndex > 0 && partIndex === 0;
    const separator = lineBreak && text && !/\s$/.test(text) && !/^\s/.test(part.text) ? " " : "";
    const runText = separator + part.text;
    text += runText;
    return { text: runText, font: part.font, font_xref: part.font_xref, size: part.size, color: part.color, flags: part.flags || 0, bounds: part.bounds, origin: part.origin, ascender: part.ascender, descender: part.descender };
  }));
  return { text, runs, parts: ordered, lines, bounds: unionBounds(ordered.map((part) => part.bounds)) };
}

/** Free space around a paragraph, so a slightly longer text neither wraps nor overflows on export. */
function editableBounds(page: PdfPageDescriptor, parts: PdfTextSpan[], paragraph: ReturnType<typeof buildParagraph>): PdfBounds {
  const { bounds, lines } = paragraph;
  const own = new Set(parts);
  const others = [...(page.text_blocks || []).filter((block) => !own.has(block)), ...(page.image_blocks || [])].map((block) => block.bounds);
  const right = bounds.x + bounds.width;
  const bottom = bounds.y + bounds.height;
  const rightLimit = Math.min(page.width - Math.min(24, bounds.x), ...others.filter((other) => other.y < bottom && bounds.y < other.y + other.height && other.x >= right - 1).map((other) => other.x - 4));
  // Lines of a paragraph would break somewhere else in a much wider box.
  const extra = lines.length === 1 ? Infinity : paragraphAlignment(parts) === "justify" ? 0 : bounds.width * 0.02;
  const width = Math.max(bounds.width, Math.min(rightLimit - bounds.x, bounds.width + extra));
  const bottomLimit = Math.min(page.height - 18, ...others.filter((other) => other.x < bounds.x + width && bounds.x < other.x + other.width && other.y >= bottom - 1).map((other) => other.y - 2));
  const height = Math.max(bounds.height, Math.min(bottomLimit - bounds.y, bounds.height + 2.6 * lines[0][0].size));
  return { ...bounds, width, height };
}

export function paragraphObject(page: PdfPageDescriptor, parts: PdfTextSpan[], paragraphId: number, zIndex: number): PdfEditorObject {
  const paragraph = buildParagraph(parts);
  const first = paragraph.parts[0];
  return createObject(page.id, "edit_text", zIndex, {
    bounds: editableBounds(page, parts, paragraph),
    payload: {
      text: paragraph.text, original_text: paragraph.text, runs: paragraph.runs, original_runs: paragraph.runs,
      original_bounds: paragraph.parts.map((part) => part.bounds), original_origin: parts.length === 1 ? first.origin : undefined, paragraph_id: paragraphId,
    },
    style: { color: `#${first.color.toString(16).padStart(6, "0")}`, fill: "#ffffff", opacity: 1, font_size: first.size, font_name: pdfFontName(first.font, first.flags || 0), align: paragraphAlignment(parts) },
  });
}

/** Line spacing and vertical offset that put the edited text on its original baselines, as the export does. */
export function linePlacement(item: PdfEditorObject, zoom: number): { lineHeight?: string; position?: "relative"; top?: number } {
  const originals = ((item.payload.original_runs as TextRun[] | undefined) || []).filter((run) => run.origin && run.text.trim());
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
  return { lineHeight: `${height * zoom}px`, position: "relative", top: (y - unionBounds(originalBounds).y - natural) * zoom };
}

function runStyles(runs: unknown) {
  return Array.isArray(runs) ? (runs as TextRun[]).flatMap((run) => Array.from(run.text || "", (character) => `${character}|${run.font_xref}|${run.size}|${run.color}|${run.flags}`)) : [];
}

/** Mirrors the export rule: a paragraph that was only selected keeps its original rendering. */
export function isTextEdited(item: PdfEditorObject): boolean {
  const { text, original_text: original, runs, original_runs: originalRuns } = item.payload;
  if (text !== original) return true;
  if (!originalRuns) return false;
  const originalBounds = item.payload.original_bounds as PdfBounds[] | undefined;
  if (originalBounds?.length) {
    const start = unionBounds(originalBounds);
    if (Math.hypot(start.x - item.bounds.x, start.y - item.bounds.y) > 0.75) return true;
  }
  if (runs === originalRuns) return false;
  const current = runStyles(runs);
  const before = runStyles(originalRuns);
  return current.length !== before.length || current.some((value, index) => value !== before[index]);
}

/** Lowercase without accents, one output character per input character so offsets stay valid. */
function fold(value: string) {
  return Array.from({ length: value.length }, (_, index) => value.charAt(index).normalize("NFD").charAt(0).toLowerCase().charAt(0)).join("");
}

let measuring: CanvasRenderingContext2D | null | undefined;

/** Share of the run's width before `index`, measured with a similar font because letters differ in width. */
function widthShare(run: TextRun, text: string, index: number) {
  if (index <= 0) return 0;
  if (index >= text.length) return 1;
  if (measuring === undefined) measuring = typeof window === "undefined" ? null : window.document.createElement("canvas").getContext("2d");
  if (!measuring) return index / text.length;
  const name = pdfFontName(run.font || "", run.flags || 0);
  const family = name.startsWith("ti") ? "Times New Roman, serif" : name.startsWith("co") ? "Courier New, monospace" : "Arial, sans-serif";
  const bold = /^(hebo|hebi|tibo|tibi|cobo|cobi)$/.test(name) ? "bold " : "";
  measuring.font = `${/^(heit|hebi|tiit|tibi|coit|cobi)$/.test(name) ? "italic " : ""}${bold}100px ${family}`;
  const total = measuring.measureText(text).width;
  return total ? measuring.measureText(text.slice(0, index)).width / total : index / text.length;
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

export function findInDocument(document: PdfEditorDocument, query: string): TextMatch[] {
  const needle = fold(query);
  if (!needle.trim()) return [];
  const edits = new Map(document.objects.filter((item) => item.type === "edit_text" && item.payload.paragraph_id !== undefined).map((item) => [`${item.page_id}:${item.payload.paragraph_id}`, item]));
  const matches: TextMatch[] = [];
  for (const page of document.pages) {
    const paragraphs = new Map<number, PdfTextSpan[]>();
    (page.text_blocks || []).forEach((block, index) => {
      const id = paragraphIdOf(block, index);
      paragraphs.set(id, [...(paragraphs.get(id) || []), block]);
    });
    for (const [paragraphId, parts] of paragraphs) {
      const edit = edits.get(`${page.id}:${paragraphId}`);
      const edited = edit && isTextEdited(edit);
      const original = buildParagraph(parts);
      // Positions inside an edited text are only known to the browser, so its paragraph is marked.
      const source = edited ? { text: String(edit.payload.text || ""), runs: [] as TextRun[], bounds: { ...original.bounds, x: edit.bounds.x, y: edit.bounds.y } } : original;
      const haystack = fold(source.text);
      for (let start = haystack.indexOf(needle); start >= 0; start = haystack.indexOf(needle, start + needle.length)) {
        const end = start + needle.length;
        matches.push({ pageId: page.id, paragraphId, objectId: edit?.id, start, end, rects: matchRects(source.runs, start, end, source.bounds) });
      }
    }
  }
  return matches;
}

/** The replacement takes the style of the first replaced character. */
export function replaceInRuns(runs: TextRun[], start: number, end: number, replacement: string): TextRun[] {
  const result: TextRun[] = [];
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

/** One mutation for any number of matches, so a "replace all" is undone in a single step. */
export function replaceMatches(document: PdfEditorDocument, matches: TextMatch[], replacement: string): EditorMutation {
  const groups = new Map<string, TextMatch[]>();
  for (const match of matches) {
    const key = `${match.pageId}:${match.paragraphId}`;
    groups.set(key, [...(groups.get(key) || []), match]);
  }
  let zIndex = document.objects.length;
  const mutations: EditorMutation[] = [];
  for (const group of groups.values()) {
    const { pageId, paragraphId, objectId } = group[0];
    const page = document.pages.find((item) => item.id === pageId);
    if (!page) continue;
    const existing = document.objects.find((item) => item.id === objectId);
    const parts = (page.text_blocks || []).filter((block, index) => paragraphIdOf(block, index) === paragraphId);
    const object = existing || paragraphObject(page, parts, paragraphId, ++zIndex);
    const original = String(object.payload.text || "");
    const stored = object.payload.runs as TextRun[] | undefined;
    let runs = stored && stored.map((run) => run.text).join("") === original ? stored : [{ text: original, size: object.style.font_size, font: object.style.font_name }];
    for (const match of [...group].sort((left, right) => right.start - left.start)) runs = replaceInRuns(runs, match.start, match.end, replacement);
    const payload = { ...object.payload, runs, text: runs.map((run) => run.text).join("") };
    mutations.push(existing ? { type: "update-object", id: existing.id, changes: { payload } } : { type: "add-object", object: { ...object, payload } });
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
