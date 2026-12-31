import { unionBounds } from "./geometry";
import { isImageEdited } from "./ObjectView";
import { applyMutation, type EditorMutation } from "./store";
import { isTextEdited, sameRuns } from "./textEdits";
import type { PdfAnnotation, PdfBounds, PdfEditorDocument, PdfEditorObject } from "./types";

export type ChangeKind = "text" | "format" | "textMoved" | "textDeleted" | "image" | "imageReplaced" | "imageDeleted" | "added" | "field" | "annotation" | "annotationDeleted"
  | "pageAdded" | "pageRemoved" | "pageRotated" | "pageCropped" | "pageOrder" | "header" | "footer" | "watermark" | "pageNumbers" | "metadata" | "bookmarks";

/** One entry of the list. Texts are only present when there is something to compare. */
export type Change = { key: string; kind: ChangeKind; pageId?: string; object?: PdfEditorObject; before?: string; after?: string; revert: EditorMutation };

const same = (left: unknown, right: unknown) => JSON.stringify(left) === JSON.stringify(right);

/** Whether an object leaves the page different from the original. Selecting something does not. */
export function isChanged(item: PdfEditorObject, original?: PdfEditorDocument): boolean {
  const { payload } = item;
  if (item.type === "edit_text") return isTextEdited(item);
  if (item.type === "edit_image") return isImageEdited(item);
  if (item.type === "edit_annotation") return payload.action === "delete" || payload.text !== undefined || payload.color !== undefined;
  if (item.type === "form_field" && payload.existing) {
    const before = original?.objects.find((field) => field.id === item.id);
    return !before || !same([before.payload, before.bounds, before.style], [payload, item.bounds, item.style]);
  }
  return true;
}

function describeObject(item: PdfEditorObject, original: PdfEditorDocument): Change {
  const { payload } = item;
  const base = { key: item.id, pageId: item.page_id, object: item, revert: { type: "remove-objects", ids: [item.id] } as EditorMutation };
  switch (item.type) {
    case "edit_text": {
      const runs = payload.original_runs as Array<{ text: string }> | undefined;
      const before = runs ? runs.map((run) => run.text).join("") : String(payload.original_text ?? "");
      const after = String(payload.text || "");
      if (!after.trim()) return { ...base, kind: "textDeleted", before };
      if (before !== after) return { ...base, kind: "text", before, after };
      const areas = payload.original_bounds as PdfBounds[] | undefined;
      const start = areas?.length ? unionBounds(areas) : item.bounds;
      const moved = Math.hypot(start.x - item.bounds.x, start.y - item.bounds.y) > 0.75 && sameRuns(runs, payload.runs);
      return { ...base, kind: moved ? "textMoved" : "format", after };
    }
    case "edit_image": return { ...base, kind: payload.action === "delete" ? "imageDeleted" : payload.action === "replace" ? "imageReplaced" : "image" };
    case "edit_annotation": {
      const before = (payload.original as PdfAnnotation | undefined)?.text;
      if (payload.action === "delete") return { ...base, kind: "annotationDeleted", before };
      return { ...base, kind: "annotation", ...(payload.text === undefined ? {} : { before, after: String(payload.text) }) };
    }
    case "form_field": {
      const field = payload.existing ? original.objects.find((candidate) => candidate.id === item.id) : undefined;
      if (!field) return { ...base, kind: "added", after: String(payload.name || "") };
      return { ...base, kind: "field", before: String(field.payload.value ?? ""), after: String(payload.value ?? ""), revert: { type: "update-object", id: item.id, changes: field } };
    }
    default: return { ...base, kind: "added", ...(payload.text || payload.url ? { after: String(payload.text || payload.url) } : {}) };
  }
}

/** Put the original pages back in order. Added pages stay where they are. */
function sortPages(document: PdfEditorDocument, original: PdfEditorDocument): EditorMutation | null {
  const order = new Map(original.pages.map((page, index) => [page.id, index]));
  const kept = document.pages.filter((page) => order.has(page.id));
  const sorted = [...kept].sort((left, right) => order.get(left.id)! - order.get(right.id)!);
  if (kept.every((page, index) => page.id === sorted[index].id)) return null;
  const target = document.pages.map((page) => order.has(page.id) ? sorted.shift()!.id : page.id);
  const mutations: EditorMutation[] = [];
  let current = document;
  target.forEach((id, index) => {
    if (current.pages[index].id === id) return;
    const move: EditorMutation = { type: "reorder-page", id, targetIndex: index };
    mutations.push(move);
    current = applyMutation(current, move);
  });
  return { type: "batch", mutations };
}

function pageChanges(document: PdfEditorDocument, original: PdfEditorDocument): Change[] {
  const changes: Change[] = [];
  const before = new Map(original.pages.map((page) => [page.id, page]));
  for (const page of document.pages) {
    const source = before.get(page.id);
    const update = (kind: ChangeKind, values: object) => changes.push({ key: `${kind}-${page.id}`, kind, pageId: page.id, revert: { type: "update-page", id: page.id, changes: values } });
    if (!source) changes.push({ key: `added-${page.id}`, kind: "pageAdded", pageId: page.id, revert: { type: "remove-pages", ids: [page.id] } });
    if ((page.rotation || 0) !== (source?.rotation || 0) && source) update("pageRotated", { rotation: source.rotation });
    if (page.crop && !same(page.crop, source?.crop)) update("pageCropped", { crop: source?.crop });
  }
  const present = new Set(document.pages.map((page) => page.id));
  original.pages.forEach((page, index) => {
    if (present.has(page.id)) return;
    // Behind the closest page that came before it, wherever that one is now.
    const previous = original.pages.slice(0, index).reverse().find((candidate) => present.has(candidate.id));
    const targetIndex = previous ? document.pages.findIndex((candidate) => candidate.id === previous.id) + 1 : 0;
    const fields = original.objects.filter((item) => item.page_id === page.id).map((object): EditorMutation => ({ type: "add-object", object }));
    changes.push({ key: `removed-${page.id}`, kind: "pageRemoved", before: String(index + 1), revert: { type: "batch", mutations: [{ type: "add-page", page, targetIndex }, ...fields] } });
  });
  const revert = sortPages(document, original);
  if (revert) changes.push({ key: "order", kind: "pageOrder", revert });
  return changes;
}

function documentChanges(document: PdfEditorDocument, original: PdfEditorDocument): Change[] {
  const [now, then] = [document.document_operations, original.document_operations];
  const names = { header: "header", footer: "footer", watermark: "watermark", page_numbers: "pageNumbers", metadata: "metadata", bookmarks: "bookmarks" } as const;
  return (Object.keys(names) as Array<keyof typeof names>).filter((name) => !same(now[name] || undefined, then[name] || undefined)).map((name) => ({
    key: `document-${name}`, kind: names[name], revert: { type: "document-operations", changes: { [name]: then[name] } } as EditorMutation,
    ...(typeof now[name] === "string" ? { after: String(now[name]) } : {}),
  }));
}

/** Everything that the export will change, in the order of the pages. */
export function listChanges(document: PdfEditorDocument, original: PdfEditorDocument): Change[] {
  const order = new Map(document.pages.map((page, index) => [page.id, index]));
  const position = (change: Change) => change.pageId === undefined ? Infinity : order.get(change.pageId) ?? Infinity;
  const objects = document.objects.filter((item) => order.has(item.page_id) && isChanged(item, original)).map((item) => describeObject(item, original));
  const top = (change: Change) => change.object?.bounds.y ?? -1;
  const paged = [...pageChanges(document, original), ...objects].sort((left, right) => position(left) === position(right) ? top(left) - top(right) : position(left) - position(right));
  return [...paged, ...documentChanges(document, original)];
}

const CONTEXT = 32;

/** The part that differs, with a little of the text around it. */
export function difference(before: string, after: string) {
  const least = Math.min(before.length, after.length);
  let start = 0;
  while (start < least && before[start] === after[start]) start += 1;
  let end = 0;
  while (end < least - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end += 1;
  // Whole words are easier to read than loose letters.
  const letter = (character = "") => /\S/.test(character);
  if (letter(before[start]) || letter(after[start])) while (start > 0 && letter(before[start - 1])) start -= 1;
  if (letter(before[before.length - 1 - end]) || letter(after[after.length - 1 - end])) while (end > 0 && letter(before[before.length - end])) end -= 1;
  const lead = before.slice(0, start);
  const tail = end ? before.slice(-end) : "";
  return {
    lead: lead.length > CONTEXT ? `…${lead.slice(-CONTEXT)}` : lead, tail: tail.length > CONTEXT ? `${tail.slice(0, CONTEXT)}…` : tail,
    removed: before.slice(0, before.length - end).slice(start), added: after.slice(0, after.length - end).slice(start),
  };
}
