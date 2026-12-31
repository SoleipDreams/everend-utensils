import type { EditorHistory, PdfEditorDocument, PdfEditorObject, PdfPageDescriptor } from "./types";

export type EditorMutation =
  | { type: "add-object"; object: PdfEditorObject }
  | { type: "update-object"; id: string; changes: Partial<PdfEditorObject> }
  | { type: "update-objects"; changes: Record<string, Partial<PdfEditorObject>> }
  | { type: "remove-objects"; ids: string[] }
  | { type: "reorder-page"; id: string; targetIndex: number }
  | { type: "update-page"; id: string; changes: Partial<PdfPageDescriptor> }
  | { type: "duplicate-page"; id: string; newId: string }
  | { type: "remove-pages"; ids: string[] }
  | { type: "batch"; mutations: EditorMutation[] }
  | { type: "add-page"; page: PdfPageDescriptor; targetIndex?: number }
  | { type: "document-operations"; changes: Partial<PdfEditorDocument["document_operations"]> };

export type HistoryAction =
  | { type: "mutate"; mutation: EditorMutation; coalesce?: string }
  /** Take back the changes made under a key, as if they had never been made. */
  | { type: "rollback"; coalesce: string }
  | { type: "undo" }
  | { type: "redo" }
  | { type: "reset"; document: PdfEditorDocument };

export function createHistory(document: PdfEditorDocument): EditorHistory {
  return { past: [], present: document, future: [] };
}

export function applyMutation(document: PdfEditorDocument, mutation: EditorMutation): PdfEditorDocument {
  switch (mutation.type) {
    case "add-object":
      return { ...document, objects: [...document.objects, mutation.object] };
    case "update-object":
      return {
        ...document,
        objects: document.objects.map((item) => item.id === mutation.id ? { ...item, ...mutation.changes } : item),
      };
    case "update-objects":
      return {
        ...document,
        objects: document.objects.map((item) => mutation.changes[item.id] ? { ...item, ...mutation.changes[item.id] } : item),
      };
    case "remove-objects": {
      const ids = new Set(mutation.ids);
      return { ...document, objects: document.objects.filter((item) => !ids.has(item.id)) };
    }
    case "reorder-page": {
      const sourceIndex = document.pages.findIndex((page) => page.id === mutation.id);
      if (sourceIndex < 0) return document;
      const pages = [...document.pages];
      const [page] = pages.splice(sourceIndex, 1);
      pages.splice(Math.max(0, Math.min(mutation.targetIndex, pages.length)), 0, page);
      return { ...document, pages };
    }
    case "update-page":
      return { ...document, pages: document.pages.map((page) => page.id === mutation.id ? { ...page, ...mutation.changes } : page) };
    case "duplicate-page": {
      const sourceIndex = document.pages.findIndex((page) => page.id === mutation.id);
      if (sourceIndex < 0) return document;
      const pages = [...document.pages];
      pages.splice(sourceIndex + 1, 0, { ...pages[sourceIndex], id: mutation.newId });
      // Form fields stay out: the copied page already contains them and their names must be unique.
      const copies = document.objects
        .filter((item) => item.page_id === mutation.id && item.type !== "form_field")
        .map((item) => ({ ...item, id: `${item.id}-${mutation.newId}`, page_id: mutation.newId }));
      return { ...document, pages, objects: [...document.objects, ...copies] };
    }
    case "remove-pages": {
      if (document.pages.length <= mutation.ids.length) return document;
      const ids = new Set(mutation.ids);
      return {
        ...document,
        pages: document.pages.filter((page) => !ids.has(page.id)),
        objects: document.objects.filter((item) => !ids.has(item.page_id)),
      };
    }
    case "add-page": {
      const pages = [...document.pages];
      pages.splice(mutation.targetIndex ?? pages.length, 0, mutation.page);
      return { ...document, pages };
    }
    case "batch":
      return mutation.mutations.reduce(applyMutation, document);
    case "document-operations":
      return { ...document, document_operations: { ...document.document_operations, ...mutation.changes } };
  }
}

export function historyReducer(history: EditorHistory, action: HistoryAction): EditorHistory {
  if (action.type === "rollback") {
    if (history.lastKey !== action.coalesce || !history.past.length) return history;
    return { past: history.past.slice(0, -1), present: history.past[history.past.length - 1], future: history.replacedFuture || [] };
  }
  if (action.type === "undo") {
    const previous = history.past[history.past.length - 1];
    if (!previous) return history;
    return { past: history.past.slice(0, -1), present: previous, future: [history.present, ...history.future] };
  }
  if (action.type === "redo") {
    const next = history.future[0];
    if (!next) return history;
    return { past: [...history.past, history.present], present: next, future: history.future.slice(1) };
  }
  if (action.type === "reset") return createHistory(action.document);
  const next = applyMutation(history.present, action.mutation);
  if (next === history.present) return history;
  if (action.coalesce && action.coalesce === history.lastKey && history.past.length) return { ...history, present: next, future: [] };
  return { past: [...history.past.slice(-99), history.present], present: next, future: [], lastKey: action.coalesce, replacedFuture: action.coalesce ? history.future : undefined };
}

export function createObject(
  pageId: string,
  type: PdfEditorObject["type"],
  zIndex: number,
  overrides: Partial<PdfEditorObject> = {},
): PdfEditorObject {
  return {
    id: crypto.randomUUID(),
    page_id: pageId,
    type,
    bounds: { x: 72, y: 72, width: 180, height: type === "text" || type === "edit_text" ? 44 : 100 },
    rotation: 0,
    z_index: zIndex,
    style: { color: "#172033", fill: "#ffffff", opacity: 1, stroke_width: 2, font_size: 14, align: "left" },
    payload: type === "text" || type === "edit_text" ? { text: type === "text" ? "Nuevo texto" : "Editar texto" } : {},
    ...overrides,
  };
}
