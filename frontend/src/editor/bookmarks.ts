import type { PdfBookmark, PdfDocumentOperations, PdfInspection, PdfPageDescriptor } from "./types";

/** The bookmarks as they will be exported: the edited list, or the original one without the removed pages. */
export function currentBookmarks(operations: PdfDocumentOperations, inspection: PdfInspection, pages: PdfPageDescriptor[]): PdfBookmark[] {
  const existing = new Set(pages.map((page) => page.id));
  const list = operations.bookmarks ?? inspection.table_of_contents.map(([level, title, page]) => ({ title, level, page_id: page > 0 ? inspection.pages[page - 1]?.id ?? null : null }));
  return normalizeLevels(list.filter((item) => item.page_id === null || existing.has(item.page_id)));
}

/** A bookmark can only be one level deeper than the one above it. */
export function normalizeLevels(list: PdfBookmark[]): PdfBookmark[] {
  let previous = 0;
  return list.map((item) => {
    previous = Math.max(1, Math.min(item.level, previous + 1));
    return item.level === previous ? item : { ...item, level: previous };
  });
}

/** Index after the last descendant. */
export function subtreeEnd(list: PdfBookmark[], index: number): number {
  let end = index + 1;
  while (end < list.length && list[end].level > list[index].level) end += 1;
  return end;
}

/** Nest or unnest a bookmark together with its descendants. */
export function shiftBookmark(list: PdfBookmark[], index: number, delta: 1 | -1): PdfBookmark[] {
  const level = list[index].level + delta;
  if (level < 1 || level > (index ? list[index - 1].level + 1 : 1)) return list;
  const end = subtreeEnd(list, index);
  return normalizeLevels(list.map((item, position) => position >= index && position < end ? { ...item, level: item.level + delta } : item));
}

/** Swap a bookmark and its descendants with the previous or next one of the same level. */
export function moveBookmark(list: PdfBookmark[], index: number, direction: 1 | -1): { list: PdfBookmark[]; index: number } {
  const { level } = list[index];
  const end = subtreeEnd(list, index);
  if (direction === 1) {
    if (end >= list.length || list[end].level !== level) return { list, index };
    const nextEnd = subtreeEnd(list, end);
    return { list: [...list.slice(0, index), ...list.slice(end, nextEnd), ...list.slice(index, end), ...list.slice(nextEnd)], index: index + nextEnd - end };
  }
  let previous = index - 1;
  while (previous >= 0 && list[previous].level > level) previous -= 1;
  if (previous < 0 || list[previous].level !== level) return { list, index };
  return { list: [...list.slice(0, previous), ...list.slice(index, end), ...list.slice(previous, index), ...list.slice(end)], index: previous };
}

/** The descendants stay and move up one level. */
export function removeBookmark(list: PdfBookmark[], index: number): PdfBookmark[] {
  const end = subtreeEnd(list, index);
  return normalizeLevels(list.flatMap((item, position) => position === index ? [] : position > index && position < end ? [{ ...item, level: item.level - 1 }] : [item]));
}

/** Added after the selected bookmark and its descendants, at the same level. */
export function insertBookmark(list: PdfBookmark[], selected: number | null, title: string, pageId: string): { list: PdfBookmark[]; index: number } {
  const index = selected === null ? list.length : subtreeEnd(list, selected);
  const level = selected === null ? 1 : list[selected].level;
  return { list: [...list.slice(0, index), { title, page_id: pageId, level }, ...list.slice(index)], index };
}
