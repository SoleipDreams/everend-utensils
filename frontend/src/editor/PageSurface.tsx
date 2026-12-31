import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState, type MouseEvent, type MutableRefObject, type PointerEvent } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { Move } from "lucide-react";
import { RichTextEditor, type EditingExit, type FontSource } from "./RichTextEditor";
import { hiddenAnnotations, ObjectView } from "./ObjectView";
import { ImageCropper, type CropDraft } from "./ImageCropper";
import { blockedBy, isImageEdited, type Sides } from "./imageEdits";
import { PageView, usePageDocument } from "./sources";
import { loadDrawings } from "./drawings";
import { boundsChanges } from "./gestures";
import { editingBackground, pageBackground } from "./textBackground";
import { annotationTypeLabel, type EditorLabels } from "./labels";
import { boundsFromPoints, displaySize, growBounds, unionBounds, type Point } from "./geometry";
import { LivePicture, OriginalRegion, WarningMark } from "./LivePicture";
import { liveView, type PageLive } from "./livePreview";
import { isTextEdited, linePlacement, markedLines, paragraphIdOf, type TextMatch, type TextRun } from "./textEdits";
import type { PdfAnnotation, PdfBounds, PdfDocumentOperations, PdfEditorObject, PdfObjectType, PdfPageDescriptor } from "./types";

export type ToolId = "select" | "crop" | "signature_area" | PdfObjectType;
export type Corner = "nw" | "ne" | "sw" | "se" | "n" | "e" | "s" | "w";
type TextParts = NonNullable<PdfPageDescriptor["text_blocks"]>;
type ScreenPoint = { x: number; y: number };

const CORNERS: Corner[] = ["n", "e", "s", "w", "nw", "ne", "sw", "se"];
export const MARK_TOOLS = new Set<ToolId>(["highlight", "underline", "strikeout", "redaction"]);
/** Marks and notes are chosen before the text below them; a frame around the text is not. */
export const FRONT_ANNOTATIONS = new Set(["Highlight", "Underline", "StrikeOut", "Squiggly", "Text", "FreeText", "Stamp", "Caret", "FileAttachment"]);

/** Without the page, what the engine cannot move is not known. */
export function isMovable(item: PdfEditorObject, page?: PdfPageDescriptor) { return !item.locked && !blockedBy(item, page, "move") && item.type !== "edit_annotation" && !(item.type === "edit_image" && item.payload.action === "delete"); }

export function paragraphRegions(page: PdfPageDescriptor) {
  const groups = new Map<number, TextParts>();
  (page.text_blocks || []).forEach((block, index) => {
    const id = paragraphIdOf(block, index);
    const parts = groups.get(id);
    if (parts) parts.push(block); else groups.set(id, [block]);
  });
  return [...groups].map(([id, parts]) => ({ id, parts, bounds: unionBounds(parts.map((part) => part.bounds)) }));
}

export type SurfaceActions = {
  pointerDown: (event: PointerEvent<HTMLDivElement>, page: PdfPageDescriptor) => void;
  pointerMove: (event: PointerEvent<HTMLDivElement>, page: PdfPageDescriptor) => void;
  pointerUp: (page: PdfPageDescriptor) => void;
  cancelDrawing: () => void;
  chooseParagraph: (page: PdfPageDescriptor, id: number, point: ScreenPoint | null) => void;
  chooseImage: (page: PdfPageDescriptor, id: string, bounds: PdfBounds, event?: PointerEvent<HTMLElement>) => void;
  chooseAnnotation: (page: PdfPageDescriptor, annotation: PdfAnnotation, event?: MouseEvent<HTMLElement>) => void;
  /** Select what is below the current selection at that point. */
  cycle: (event: MouseEvent<HTMLElement>, page: PdfPageDescriptor) => void;
  startEditing: (object: PdfEditorObject, point: ScreenPoint) => void;
  startDrag: (event: PointerEvent<HTMLElement>, object: PdfEditorObject) => void;
  startResize: (event: PointerEvent<HTMLElement>, object: PdfEditorObject, corner: Corner) => void;
  drag: (event: PointerEvent<HTMLElement>, page: PdfPageDescriptor) => void;
  finishDrag: (event: PointerEvent<HTMLElement>, page: PdfPageDescriptor) => void;
  cancelDrag: () => void;
  doubleClick: (page: PdfPageDescriptor) => void;
  changeCrop: (sides: Sides) => void;
  changeText: (object: PdfEditorObject, text: string, runs: TextRun[]) => void;
  endEditing: (id: string, exit?: EditingExit) => void;
};

/** The picture shows how these look, but not what they do, so their marks stay on the page. */
const MARKED = new Set<PdfObjectType>(["link", "form_field", "note"]);

/** The page shows through the text field, except when the text could not be read on it. */
function editingBackgroundOverride(readable: string, page: string | undefined) { return readable === (page || "#ffffff") ? undefined : readable; }

/** Color behind each edited paragraph, read from the drawn page to cover the original letters. */
function usePageBackgrounds(stage: MutableRefObject<HTMLDivElement | null>, page: PdfPageDescriptor, objects: PdfEditorObject[], editingId: string | null, rendered: number) {
  const [colors, setColors] = useState<Record<string, string>>({});
  const missing = objects.filter((item) => item.type === "edit_text" && !colors[item.id] && (item.id === editingId || isTextEdited(item)));
  const key = missing.map((item) => item.id).join();
  useLayoutEffect(() => {
    if (!rendered || !missing.length) return;
    const canvas = stage.current?.querySelector<HTMLCanvasElement>(".pdf-canvas-host canvas");
    const found = missing.flatMap((item) => {
      const originals = item.payload.original_bounds as PdfBounds[] | undefined;
      const color = originals?.length ? pageBackground(canvas, page, growBounds(unionBounds(originals), 1)) : undefined;
      return color ? [[item.id, color] as const] : [];
    });
    if (found.length) setColors((current) => ({ ...current, ...Object.fromEntries(found) }));
  // The ids say which colors are missing.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, rendered]);
  return colors;
}

/** One page with everything drawn on it: the PDF, its editable regions, the objects and the previews. */
export function PageSurface({ page, index, pageCount, objects, matches, currentMatch, operations, mainPath, mainDocument, fontSource, zoom, tool, selectedIds, editingTextId, editPoint, draftBounds, draftPoints, live, repeated, crop, areas, actions, labels: c }: {
  page: PdfPageDescriptor; index: number; pageCount: number; objects: PdfEditorObject[]; matches: TextMatch[]; currentMatch?: TextMatch; operations: PdfDocumentOperations;
  mainPath: string; mainDocument: PDFDocumentProxy; fontSource?: FontSource; zoom: number; tool: ToolId; selectedIds: string[]; editingTextId: string | null; editPoint: MutableRefObject<ScreenPoint | null>;
  draftBounds: Record<string, PdfBounds>; draftPoints: Point[]; live?: PageLive; actions: SurfaceActions;
  /** Previews of a change made to every appearance of an image. */
  repeated?: PdfEditorObject[]; crop?: CropDraft | null; areas?: Array<{ className: string; bounds: PdfBounds; text?: string }>; labels: EditorLabels;
}) {
  const [hovered, setHovered] = useState<string | null>(null);
  const pageDocument = usePageDocument(page, mainPath, mainDocument);
  const stage = useRef<HTMLDivElement>(null);
  const [rendered, setRendered] = useState(0);
  const handleRendered = useCallback(() => setRendered((count) => count + 1), []);
  const backgrounds = usePageBackgrounds(stage, page, objects, editingTextId, rendered);
  // Read once the page is on screen, so that it does not delay its first drawing.
  useEffect(() => {
    if (rendered && pageDocument && page.source_index !== undefined) void loadDrawings(page.source_path || mainPath, page.source_index, pageDocument);
  }, [rendered > 0, pageDocument, page.source_index, page.source_path, mainPath]);
  const drawing = tool !== "select" && tool !== "edit_text";
  const place = (bounds: PdfBounds) => ({ left: bounds.x * zoom, top: bounds.y * zoom, width: bounds.width * zoom, height: bounds.height * zoom });
  const visibleArea = page.crop || { x: 0, y: 0, width: page.width, height: page.height };
  const furniture = displaySize({ ...page, width: visibleArea.width, height: visibleArea.height });
  const footerText = [operations.footer?.trim(), operations.page_numbers ? `${index + 1} / ${pageCount}` : ""].filter(Boolean).join("  ");
  const draftArea = draftPoints.length > 1 && tool !== "ink" ? boundsFromPoints([draftPoints[0], draftPoints[draftPoints.length - 1]]) : null;
  const draftMarks = draftArea && MARK_TOOLS.has(tool) && tool !== "redaction" ? markedLines(page, draftArea) : [];
  const readable = (item: PdfEditorObject) => editingBackground([item.style.color || "", ...((item.payload.runs as TextRun[] | undefined) || []).map((run) => `#${(run.color || 0).toString(16).padStart(6, "0")}`)], backgrounds[item.id]);
  const picture = live?.picture || null;
  const view = liveView(picture, [...objects, ...(repeated || [])], crop ? { ...draftBounds, [crop.id]: crop.area } : draftBounds, editingTextId);
  const masks: Array<{ bounds: PdfBounds; background?: string }> = [...objects, ...(repeated || [])].flatMap((item) => {
    // What the picture shows of it needs no cover. If it is out of date, the original page is put back first.
    if (view.settled.has(item.id) || (view.replaced.has(item.id) && !view.outdated.has(item.id))) return [];
    if (item.type === "edit_text" && (editingTextId === item.id || isTextEdited(item))) {
      const background = editingTextId === item.id ? readable(item) : backgrounds[item.id];
      return ((item.payload.original_bounds as PdfBounds[] | undefined) || []).map((bounds) => ({ bounds, background }));
    }
    return item.type === "edit_image" && isImageEdited({ ...item, bounds: draftBounds[item.id] || item.bounds }) ? [{ bounds: growBounds(item.payload.original_bounds as PdfBounds, 1) }] : [];
  });
  const deleted = new Set(objects.filter((item) => item.type === "edit_annotation" && item.payload.action === "delete").map((item) => item.payload.xref));
  const hover = (id: string) => ({ onPointerEnter: () => setHovered(id), onPointerLeave: () => setHovered(null) });
  const highlight = (id: string) => `content-hover-highlight ${hovered === id ? "visible" : ""}`;

  return <div ref={stage} className="page-stage" style={{ width: page.width * zoom, height: page.height * zoom, transform: `translate(-50%, -50%) rotate(${page.rotation}deg)` }}>
    <PageView page={page} mainPath={mainPath} mainDocument={mainDocument} scale={zoom} hidden={hiddenAnnotations(objects)} eager onRendered={handleRendered} />
    {picture && <LivePicture picture={picture} />}
    <div data-page-id={page.id} className={`editor-overlay tool-${tool} ${drawing ? "drawing" : ""}`} onDoubleClick={() => { if (!drawing) actions.doubleClick(page); }} onPointerDown={(event) => actions.pointerDown(event, page)} onPointerMove={(event) => actions.pointerMove(event, page)} onPointerUp={() => actions.pointerUp(page)} onPointerCancel={actions.cancelDrawing}
      onPointerDownCapture={(event) => { if (event.altKey && event.button === 0 && !drawing) { event.preventDefault(); event.stopPropagation(); actions.cycle(event, page); } }}
      onClickCapture={(event) => { if (event.altKey && event.detail > 0) { event.preventDefault(); event.stopPropagation(); } }}>
      {page.image_blocks?.map((image) => <Fragment key={image.id}>
        <div className={`${highlight(image.id)} image-hover-highlight`} style={place(image.bounds)} />
        <button type="button" className="image-hit-area" aria-label={c.selectImage} style={place(image.bounds)} {...hover(image.id)}
          onPointerDown={(event) => { if (!drawing && event.button === 0) { event.stopPropagation(); actions.chooseImage(page, image.id, image.bounds, event); } }} onPointerMove={(event) => actions.drag(event, page)} onPointerUp={(event) => actions.finishDrag(event, page)} onPointerCancel={actions.cancelDrag}
          onClick={(event) => { if (!drawing && event.detail === 0) actions.chooseImage(page, image.id, image.bounds); }} />
      </Fragment>)}
      {paragraphRegions(page).map(({ id, bounds }) => <Fragment key={`paragraph-${id}`}>
        <div className={highlight(`paragraph-${id}`)} style={place(bounds)} />
        <button type="button" className="text-hit-area" data-page={page.id} data-paragraph={id} aria-label={c.selectParagraph} style={place(bounds)} {...hover(`paragraph-${id}`)} onClick={(event) => { if (!drawing) actions.chooseParagraph(page, id, event.detail === 0 && !event.clientX && !event.clientY ? null : { x: event.clientX, y: event.clientY }); }} />
      </Fragment>)}
      {tool === "select" && page.annotations?.filter((annotation) => !deleted.has(annotation.xref)).map((annotation) => <Fragment key={`annotation-${annotation.xref}`}>
        <div className={highlight(`annotation-${annotation.xref}`)} style={place(annotation.bounds)} />
        <button type="button" className={`annotation-hit-area ${FRONT_ANNOTATIONS.has(annotation.type) ? "front" : ""}`} aria-label={`${c.selectAnnotation}: ${annotationTypeLabel(annotation.type, c)}`} title={annotation.text || undefined} style={place(annotation.bounds)} {...hover(`annotation-${annotation.xref}`)} onClick={(event) => actions.chooseAnnotation(page, annotation, event)} />
      </Fragment>)}
      {[...view.outdated].map(([id, bounds]) => <OriginalRegion key={`outdated-${id}`} stage={stage} bounds={bounds} zoom={zoom} />)}
      {masks.map(({ bounds, background }, position) => <div key={`mask-${position}`} className="edit-text-mask" style={{ ...place(bounds), background }} />)}
      {matches.map((match, position) => match.rects.map((rect, part) => <div key={`match-${position}-${part}`} className={`find-match ${match === currentMatch ? "current" : ""}`} style={place(rect)} />))}
      {repeated?.map((item) => !view.settled.has(item.id) && <div key={item.id} className="image-repeated-preview" style={{ ...place(item.bounds), transform: item.rotation ? `rotate(${item.rotation}deg)` : undefined }}><ObjectView item={item} bounds={item.bounds} zoom={zoom} pageDocument={pageDocument} page={page} /></div>)}
      {objects.map((stored) => {
        const bounds = draftBounds[stored.id] || stored.bounds;
        const item = draftBounds[stored.id] ? { ...stored, ...boundsChanges(stored, bounds) } : stored;
        const selected = selectedIds.includes(item.id);
        const cropping = crop?.id === item.id ? crop : null;
        const editing = item.type === "edit_text" && editingTextId === item.id;
        return <div key={item.id} className={`editor-object object-${item.type} ${item.type === "edit_annotation" ? `annotation-${item.payload.annotation_type}` : ""} ${selected ? "selected" : ""} ${item.locked ? "locked" : ""}`} style={{ ...place(bounds), color: item.style.color, background: item.type === "redaction" && !view.settled.has(item.id) ? item.style.fill : undefined, transform: item.rotation ? `rotate(${item.rotation}deg)` : undefined }}
          onPointerDown={(event) => {
            if (item.type === "edit_text" && !item.locked && !drawing && !event.shiftKey && !event.ctrlKey) { event.stopPropagation(); actions.startEditing(item, { x: event.clientX, y: event.clientY }); } else actions.startDrag(event, item);
          }} onPointerMove={(event) => actions.drag(event, page)} onPointerUp={(event) => actions.finishDrag(event, page)} onPointerCancel={actions.cancelDrag}
          // The press that opened the text is still aimed at the box: left alone, it would take the caret away at once.
          onMouseDown={(event) => { if (editing && !(event.target as HTMLElement).closest("[contenteditable], input, select, button")) event.preventDefault(); }}>
          {editing
            ? <RichTextEditor key={item.id} object={item} zoom={zoom} initialPoint={editPoint.current} fontSource={fontSource} placement={linePlacement(item, zoom)} background={editingBackgroundOverride(readable(item), backgrounds[item.id])} label={c.editParagraph} onChange={(text, runs) => actions.changeText(item, text, runs)} onBlur={() => actions.endEditing(item.id)} onExit={(exit) => actions.endEditing(item.id, exit)} />
            : view.settled.has(item.id) && !MARKED.has(item.type) ? null
            : <div className="object-content" style={{ opacity: item.style.opacity ?? 1 }}><ObjectView item={cropping ? { ...item, payload: { ...item.payload, crop: undefined } } : item} bounds={bounds} zoom={zoom} fontSource={fontSource} pageDocument={pageDocument} page={page} /></div>}
          {cropping && <ImageCropper draft={cropping} rotation={item.rotation} pageRotation={page.rotation} zoom={zoom} onChange={actions.changeCrop} />}
          {selected && !cropping && isMovable(item, page) && !drawing && item.type !== "note" && <>
            {item.type === "edit_text" && <span className="move-handle" title={c.move} onPointerDown={(event) => actions.startDrag(event, item)}><Move size={12} /></span>}
            {CORNERS.map((corner) => <span key={corner} className={`resize-handle ${corner}`} onPointerDown={(event) => actions.startResize(event, item, corner)} />)}
          </>}
        </div>;
      })}
      {live && objects.map((item) => live.warnings.has(item.id) && !draftBounds[item.id] && <WarningMark key={`warning-${item.id}`} warnings={live.warnings.get(item.id)!} bounds={picture?.drawn.get(item.id) || item.bounds} zoom={zoom} rotation={page.rotation} labels={c} />)}
      {areas?.map((area) => <div key={area.className} className={`page-area ${area.className}`} style={place(area.bounds)}>{area.text}</div>)}
      {page.crop && <div className="crop-area" style={place(page.crop)} />}
      {(operations.header?.trim() || operations.watermark?.trim() || footerText) && <div className="page-furniture" style={place(visibleArea)}><div style={{ width: furniture.width * zoom, height: furniture.height * zoom, transform: `translate(-50%, -50%) rotate(${-page.rotation}deg)`, fontSize: 9 * zoom }}>
        {operations.header?.trim() && <span style={{ top: 18 * zoom }}>{operations.header}</span>}
        {operations.watermark?.trim() && <span className="watermark-preview" style={{ top: "50%", fontSize: Math.min(42, 1.7 * furniture.width / operations.watermark.length) * zoom }}>{operations.watermark}</span>}
        {footerText && <span style={{ bottom: 20 * zoom }}>{footerText}</span>}
      </div></div>}
      {tool === "ink" && draftPoints.length > 1 && <svg className="draft-ink"><polyline points={draftPoints.map(([x, y]) => `${x * zoom},${y * zoom}`).join(" ")} fill="none" stroke="#172033" strokeWidth={2 * zoom} strokeLinecap="round" strokeLinejoin="round" /></svg>}
      {draftArea && (draftMarks.length ? draftMarks : [draftArea]).map((bounds, position) => <div key={`draft-${position}`} className="draft-area" style={place(bounds)} />)}
    </div>
  </div>;
}
