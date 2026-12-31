import { memo, useEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { ArrowDown, ArrowUp, BookmarkPlus, Bookmark, Files, IndentDecrease, IndentIncrease, MessageSquareText, Pencil, Trash2 } from "lucide-react";
import { insertBookmark, moveBookmark, removeBookmark, shiftBookmark } from "./bookmarks";
import { displaySize } from "./geometry";
import { annotationTypeLabel, type EditorLabels } from "./labels";
import { PageView } from "./sources";
import type { PdfAnnotation, PdfBookmark, PdfEditorObject, PdfPageDescriptor } from "./types";

export type SidebarTab = "pages" | "bookmarks" | "annotations";

export function SidebarTabs({ tab, onTab, labels: c }: { tab: SidebarTab; onTab: (tab: SidebarTab) => void; labels: EditorLabels }) {
  const tabs = [["pages", c.pages, Files], ["bookmarks", c.bookmarks, Bookmark], ["annotations", c.annotations, MessageSquareText]] as const;
  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    event.stopPropagation();
    const next = (tabs.findIndex(([id]) => id === tab) + step + tabs.length) % tabs.length;
    onTab(tabs[next][0]);
    event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
  }
  return <div className="sidebar-tabs" role="tablist" aria-label={c.sidebar} onKeyDown={onKeyDown}>
    {tabs.map(([id, label, Icon]) => <button key={id} id={`sidebar-tab-${id}`} role="tab" aria-selected={tab === id} aria-controls="sidebar-panel" tabIndex={tab === id ? 0 : -1} title={label} aria-label={label} onClick={() => onTab(id)}><Icon size={17} /></button>)}
  </div>;
}

type ThumbnailActions = { select: (event: MouseEvent, pageId: string) => void; reorder: (pageId: string, targetIndex: number) => void };

const Thumbnail = memo(function Thumbnail({ page, index, active, selected, mainPath, mainDocument, actions, label }: {
  page: PdfPageDescriptor; index: number; active: boolean; selected: boolean; mainPath: string; mainDocument: PDFDocumentProxy; actions: { current: ThumbnailActions }; label: string;
}) {
  const size = displaySize(page);
  return <button id={`thumbnail-${page.id}`} aria-label={`${label} ${index + 1}`} aria-current={active ? "page" : undefined} draggable onDragStart={(event) => event.dataTransfer.setData("text/page-id", page.id)} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); actions.current.reorder(event.dataTransfer.getData("text/page-id"), index); }} className={`page-thumbnail ${active ? "active" : ""} ${selected ? "selected" : ""}`} onClick={(event) => actions.current.select(event, page.id)}>
    <PageView page={page} mainPath={mainPath} mainDocument={mainDocument} scale={Math.min(130 / size.width, 170 / size.height)} rotation={page.rotation} /><span>{index + 1}</span>
  </button>;
});

export function ThumbnailList({ pages, activePageId, selectedPageIds, mainPath, mainDocument, onSelect, onReorder, labels: c }: {
  pages: PdfPageDescriptor[]; activePageId: string; selectedPageIds: string[]; mainPath: string; mainDocument: PDFDocumentProxy;
  onSelect: ThumbnailActions["select"]; onReorder: ThumbnailActions["reorder"]; labels: EditorLabels;
}) {
  // Hundreds of thumbnails must not be drawn again on every keystroke, so their actions keep one identity.
  const actions = useRef<ThumbnailActions>({ select: onSelect, reorder: onReorder });
  actions.current = { select: onSelect, reorder: onReorder };
  const selected = new Set(selectedPageIds);
  return <div className="thumbnail-list">{pages.map((page, index) => <Thumbnail key={page.id} page={page} index={index} active={page.id === activePageId} selected={selected.has(page.id)} mainPath={mainPath} mainDocument={mainDocument} actions={actions} label={c.goToPage} />)}</div>;
}

export function BookmarkPanel({ bookmarks, pages, activePageId, onChange, onGo, labels: c }: {
  bookmarks: PdfBookmark[]; pages: PdfPageDescriptor[]; activePageId: string; onChange: (bookmarks: PdfBookmark[]) => void; onGo: (pageId: string) => void; labels: EditorLabels;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const [renaming, setRenaming] = useState<{ index: number; title: string } | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const focusRow = useRef<number | null>(null);
  const current = selected !== null && selected < bookmarks.length ? selected : null;
  const pageNumbers = new Map(pages.map((page, index) => [page.id, index + 1]));

  useEffect(() => {
    if (focusRow.current === null) return;
    list.current?.querySelectorAll<HTMLElement>(".bookmark-row")[focusRow.current]?.focus();
    focusRow.current = null;
  });

  const change = (next: PdfBookmark[], index: number | null) => {
    if (next !== bookmarks) onChange(next);
    setSelected(index);
    focusRow.current = index;
  };
  const move = (direction: 1 | -1) => { if (current !== null) { const next = moveBookmark(bookmarks, current, direction); change(next.list, next.index); } };
  const shift = (delta: 1 | -1) => { if (current !== null) change(shiftBookmark(bookmarks, current, delta), current); };
  const remove = () => { if (current !== null) { const next = removeBookmark(bookmarks, current); change(next, next.length ? Math.min(current, next.length - 1) : null); } };
  const rename = () => { if (current !== null) setRenaming({ index: current, title: bookmarks[current].title }); };
  const add = () => {
    const next = insertBookmark(bookmarks, current, `${c.pageName} ${pageNumbers.get(activePageId) ?? 1}`, activePageId);
    onChange(next.list);
    setSelected(next.index);
    setRenaming({ index: next.index, title: next.list[next.index].title });
  };
  const finishRename = (save: boolean) => {
    if (!renaming) return;
    const title = renaming.title.trim();
    if (save && title && title !== bookmarks[renaming.index]?.title) onChange(bookmarks.map((item, index) => index === renaming.index ? { ...item, title } : item));
    focusRow.current = renaming.index;
    setRenaming(null);
  };

  function onKeyDown(event: KeyboardEvent) {
    if (current === null) return;
    const actions: Record<string, () => void> = event.altKey
      ? { ArrowUp: () => move(-1), ArrowDown: () => move(1), ArrowLeft: () => shift(-1), ArrowRight: () => shift(1) }
      : { ArrowUp: () => change(bookmarks, Math.max(0, current - 1)), ArrowDown: () => change(bookmarks, Math.min(bookmarks.length - 1, current + 1)), Delete: remove, F2: rename };
    if (!actions[event.key]) return;
    event.preventDefault();
    // Otherwise the page would receive the same key.
    event.stopPropagation();
    actions[event.key]();
  }

  return <>
    <ul className="sidebar-list" ref={list} aria-label={c.bookmarks}>
      {!bookmarks.length && <li className="sidebar-empty">{c.noBookmarks}</li>}
      {bookmarks.map((item, index) => <li key={index} style={{ paddingLeft: Math.min(item.level - 1, 6) * 12 }}>
        {renaming?.index === index
          ? <input autoFocus aria-label={c.bookmarkTitle} value={renaming.title} onFocus={(event) => event.target.select()} onChange={(event) => setRenaming({ index, title: event.target.value })} onBlur={() => finishRename(true)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finishRename(event.key === "Enter"); } }} />
          : <button className={`bookmark-row ${current === index ? "selected" : ""}`} aria-current={current === index ? "true" : undefined} title={item.title} onFocus={() => setSelected(index)} onKeyDown={onKeyDown} onDoubleClick={() => setRenaming({ index, title: item.title })} onClick={() => { setSelected(index); if (item.page_id) onGo(item.page_id); }}><span>{item.title}</span><small>{item.page_id ? pageNumbers.get(item.page_id) : ""}</small></button>}
      </li>)}
    </ul>
    <div className="page-manage bookmark-actions">
      <button title={c.addBookmark} aria-label={c.addBookmark} onClick={add}><BookmarkPlus size={16} /></button>
      {([[`${c.renameBookmark} (F2)`, c.renameBookmark, Pencil, rename], [`${c.moveUp} (Alt+↑)`, c.moveUp, ArrowUp, () => move(-1)], [`${c.moveDown} (Alt+↓)`, c.moveDown, ArrowDown, () => move(1)], [`${c.outdent} (Alt+←)`, c.outdent, IndentDecrease, () => shift(-1)], [`${c.indent} (Alt+→)`, c.indent, IndentIncrease, () => shift(1)], [c.deleteBookmark, c.deleteBookmark, Trash2, remove]] as const)
        .map(([title, label, Icon, action]) => <button key={label} title={title} aria-label={label} disabled={current === null} onClick={action}><Icon size={16} /></button>)}
    </div>
  </>;
}

export function AnnotationPanel({ pages, objects, selectedId, onSelect, onRestore, labels: c }: {
  pages: PdfPageDescriptor[]; objects: PdfEditorObject[]; selectedId?: string; onSelect: (page: PdfPageDescriptor, annotation: PdfAnnotation) => void; onRestore: (objectId: string) => void; labels: EditorLabels;
}) {
  const edits = new Map(objects.filter((item) => item.type === "edit_annotation").map((item) => [`${item.page_id}:${item.payload.xref}`, item]));
  const groups = pages.flatMap((page, index) => page.annotations?.length ? [{ page, number: index + 1, annotations: page.annotations }] : []);
  return <ul className="sidebar-list" aria-label={c.annotations}>
    {!groups.length && <li className="sidebar-empty">{c.noAnnotations}</li>}
    {groups.map(({ page, number, annotations }) => <li key={page.id}>
      <strong className="annotation-page">{c.pageName} {number}</strong>
      <ul>{annotations.map((annotation) => {
        const edit = edits.get(`${page.id}:${annotation.xref}`);
        const deleted = edit?.payload.action === "delete";
        const text = String(edit?.payload.text ?? annotation.text).trim();
        return <li key={annotation.xref}><button className={`annotation-row ${edit && edit.id === selectedId ? "selected" : ""} ${deleted ? "deleted" : ""}`} aria-current={edit && edit.id === selectedId ? "true" : undefined} title={deleted ? c.restoreAnnotation : text || undefined} onClick={() => deleted ? onRestore(edit.id) : onSelect(page, annotation)}>
          <i style={{ background: String(edit?.payload.color ?? annotation.color ?? "transparent") }} /><span><b>{annotationTypeLabel(annotation.type, c)}</b>{text && <small>{text}</small>}{deleted && <em>{c.annotationDeleted}</em>}</span>
        </button></li>;
      })}</ul>
    </li>)}
  </ul>;
}
