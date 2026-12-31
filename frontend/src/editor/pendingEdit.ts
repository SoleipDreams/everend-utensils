import type { EditorMutation } from "./store";
import type { PdfBounds, PdfEditorObject } from "./types";

/**
 * Original content that is selected but not changed. It is only added to the document together
 * with its first change, so that looking at something neither modifies the file nor can be undone.
 */
export type PendingEdit = { object: PdfEditorObject; mutation: EditorMutation };

/** The lines of the page can arrive after the text is open. They only change the space it can use. */
export function withBounds({ object, mutation }: PendingEdit, bounds: PdfBounds): PendingEdit {
  const resized = { ...object, bounds };
  const replace = (item: EditorMutation): EditorMutation => item.type === "batch" ? { ...item, mutations: item.mutations.map(replace) } : item.type === "add-object" && item.object.id === object.id ? { ...item, object: resized } : item;
  return { object: resized, mutation: replace(mutation) };
}

export function touches(mutation: EditorMutation, id: string): boolean {
  switch (mutation.type) {
    case "update-object": return mutation.id === id;
    case "update-objects": return id in mutation.changes;
    case "remove-objects": return mutation.ids.includes(id);
    case "batch": return mutation.mutations.some((item) => touches(item, id));
    default: return false;
  }
}

/** The mutation to store, or null when it only discards the content that was not changed. */
export function withPending(pending: PendingEdit | null, mutation: EditorMutation): EditorMutation | null {
  if (!pending || !touches(mutation, pending.object.id)) return mutation;
  if (mutation.type === "remove-objects" && mutation.ids.length === 1) return null;
  return { type: "batch", mutations: [pending.mutation, mutation] };
}
