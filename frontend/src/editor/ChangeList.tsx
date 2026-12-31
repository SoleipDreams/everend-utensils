import { Undo2, X } from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { difference, type Change, type ChangeKind } from "./changes";
import { objectTypeLabel, type EditorLabels } from "./labels";
import { AssetImage, PageRegion } from "./sources";
import type { PdfBounds, PdfEditorDocument } from "./types";
import "./textTools.css";

function kindLabel(change: Change, c: EditorLabels) {
  const names: Record<ChangeKind, string> = {
    text: c.changeText, format: c.changeFormat, textMoved: c.changeTextMoved, textDeleted: c.changeTextDeleted, image: c.changeImage, imageReplaced: c.changeImageReplaced, imageDeleted: c.changeImageDeleted,
    added: c.changeAdded.replace("{what}", objectTypeLabel(change.object?.type || "", c)), field: c.changeField, annotation: c.changeAnnotation, annotationDeleted: c.changeAnnotationDeleted,
    pageAdded: c.changePageAdded, pageRemoved: c.changePageRemoved.replace("{page}", change.before || ""), pageRotated: c.changePageRotated, pageCropped: c.changePageCropped, pageOrder: c.changePageOrder,
    header: c.header, footer: c.footer, watermark: c.watermark, pageNumbers: c.numbers, metadata: c.metadata, bookmarks: c.changeBookmarks,
  };
  return names[change.kind];
}

function Comparison({ change, document, mainPath, mainDocument, labels: c }: { change: Change; document: PdfEditorDocument; mainPath: string; mainDocument: PDFDocumentProxy; labels: EditorLabels }) {
  const { before, after, object } = change;
  if (change.kind === "pageRemoved") return null;
  if (before !== undefined && after !== undefined) {
    const { lead, removed, added, tail } = difference(before, after);
    return <dl><dt>{c.changeBefore}</dt><dd>{lead}<del>{removed}</del>{tail}</dd><dt>{c.changeAfter}</dt><dd>{lead}<ins>{added}</ins>{tail}</dd></dl>;
  }
  if (object?.type === "edit_image") {
    const page = document.pages.find((item) => item.id === object.page_id);
    const bounds = object.payload.original_bounds as PdfBounds;
    const known = page?.kind === "source" && (page.source_path || mainPath) === mainPath;
    return <dl className="change-pictures">
      {known && <><dt>{c.changeBefore}</dt><dd><PageRegion document={mainDocument} pageIndex={page.source_index || 0} bounds={bounds} /></dd></>}
      {change.kind === "imageReplaced" && <><dt>{c.changeAfter}</dt><dd><AssetImage path={String(object.payload.path || "")} fit="fit" /></dd></>}
    </dl>;
  }
  const text = before ?? after;
  return text ? <p>{before === undefined ? text : <del>{text}</del>}</p> : null;
}

/** What the export will change, with a way to see each place and to take back only that. */
export function ChangeList({ changes, document, mainPath, mainDocument, onGo, onRevert, onClose, labels: c }: {
  changes: Change[]; document: PdfEditorDocument; mainPath: string; mainDocument: PDFDocumentProxy; onGo: (change: Change) => void; onRevert: (change: Change) => void; onClose?: () => void; labels: EditorLabels;
}) {
  return <section className="change-list" aria-label={c.changes}>
    {onClose && <header><strong>{c.changes} ({changes.length})</strong><button className="icon-button" aria-label={`${c.close}: ${c.changes}`} title={c.close} onClick={onClose}><X size={16} /></button></header>}
    {changes.length ? <ul>{changes.map((change) => {
      const number = change.pageId === undefined ? 0 : document.pages.findIndex((page) => page.id === change.pageId) + 1;
      const title = <><small>{number ? `${c.pageName} ${number}` : c.wholeDocument}</small><strong>{kindLabel(change, c)}</strong></>;
      const label = `${number ? `${c.pageName} ${number}` : c.wholeDocument}, ${kindLabel(change, c)}`;
      return <li key={change.key}>
        <div>
          {number ? <button className="change-go" aria-label={`${c.changeGo}: ${label}`} title={c.changeGo} onClick={() => onGo(change)}>{title}</button> : <span className="change-go">{title}</span>}
          <Comparison change={change} document={document} mainPath={mainPath} mainDocument={mainDocument} labels={c} />
        </div>
        <button className="secondary-button compact" aria-label={`${c.changeUndo}: ${label}`} onClick={() => onRevert(change)}><Undo2 size={14} />{c.changeUndo}</button>
      </li>;
    })}</ul> : <p className="change-empty">{c.noChanges}</p>}
  </section>;
}
