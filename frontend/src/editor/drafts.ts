import type { PdfEditorDocument } from "./types";

export const DRAFT_PREFIX = "everend-pdf-editor-draft:";

export type LocalPdfDraft = {
  path: string;
  fingerprint: string;
  savedAt: string;
};

/** Refresh extracted regions without discarding page order, edits, or imported pages. */
export function refreshDraftInspection(saved: PdfEditorDocument, fresh: PdfEditorDocument, sourcePath: string): PdfEditorDocument {
  return {
    ...saved,
    pages: saved.pages.map((page) => {
      if (page.kind !== "source" || page.source_index === undefined || (page.source_path && page.source_path !== sourcePath)) return page;
      const source = fresh.pages.find((candidate) => candidate.source_index === page.source_index);
      return source ? { ...page, text_blocks: source.text_blocks, image_blocks: source.image_blocks, annotations: source.annotations } : page;
    }),
  };
}

export function localDraftKey(path: string, fingerprint: string) {
  return `${DRAFT_PREFIX}${encodeURIComponent(path)}:${fingerprint}`;
}

export function saveLocalPdfDraft(path: string, fingerprint: string, document: PdfEditorDocument) {
  window.localStorage.setItem(localDraftKey(path, fingerprint), JSON.stringify({
    path,
    fingerprint,
    document,
    saved_at: new Date().toISOString(),
  }));
}

export function listLocalPdfDrafts(): LocalPdfDraft[] {
  const drafts: LocalPdfDraft[] = [];
  try {
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const key = window.localStorage.key(index);
      if (!key?.startsWith(DRAFT_PREFIX)) continue;
      try {
        const value = JSON.parse(window.localStorage.getItem(key) || "null") as {
          path?: unknown;
          fingerprint?: unknown;
          saved_at?: unknown;
          document?: { pages?: unknown; objects?: unknown };
        } | null;
        if (!value || !value.document || !Array.isArray(value.document.pages) || !Array.isArray(value.document.objects)) continue;
        const identifier = key.slice(DRAFT_PREFIX.length);
        const separator = identifier.lastIndexOf(":");
        const path = typeof value.path === "string" ? value.path : decodeURIComponent(identifier.slice(0, separator));
        const fingerprint = typeof value.fingerprint === "string" ? value.fingerprint : identifier.slice(separator + 1);
        if (!path || !fingerprint) continue;
        drafts.push({ path, fingerprint, savedAt: typeof value.saved_at === "string" ? value.saved_at : "" });
      } catch {
        // Skip an invalid draft while keeping the rest of the saved list available.
      }
    }
  } catch {
    return [];
  }
  return drafts
    .sort((left, right) => right.savedAt.localeCompare(left.savedAt))
    .filter((draft, index, all) => all.findIndex((item) => item.path === draft.path && item.fingerprint === draft.fingerprint) === index)
    .slice(0, 10);
}
