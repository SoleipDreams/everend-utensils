import type { ReactNode } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { ImageOff, Link, MessageSquare } from "lucide-react";
import { RichTextPreview, type FontSource } from "./RichTextEditor";
import { AssetImage, PageRegion } from "./sources";
import { mapFromOriginal, sameBounds, type Point } from "./geometry";
import { isTextEdited, linePlacement } from "./textEdits";
import type { PdfAnnotation, PdfBounds, PdfEditorObject } from "./types";

export function textStyle(item: PdfEditorObject, zoom: number) {
  const fontName = item.style.font_name || "helv";
  const family = fontName.startsWith("ti") ? "Times New Roman, serif" : fontName.startsWith("co") ? "Courier New, monospace" : "Arial, sans-serif";
  return {
    fontSize: (item.style.font_size || 14) * zoom, fontFamily: family, lineHeight: 1.2, textAlign: item.style.align || "left" as const,
    fontWeight: /bo|bi$/.test(fontName) ? 700 : 400, fontStyle: /it|bi$/.test(fontName) ? "italic" : "normal", width: "100%",
  };
}

function editedLineStyle(item: PdfEditorObject, zoom: number) {
  const base = textStyle(item, zoom);
  const original = String(item.payload.original_text || "");
  const originalBounds = item.payload.original_bounds as PdfBounds[] | undefined;
  const context = window.document.createElement("canvas").getContext("2d");
  if (context) context.font = `${base.fontStyle} ${base.fontWeight} ${item.style.font_size || 14}px ${base.fontFamily}`;
  const measured = context && !original.includes("\n") ? context.measureText(original).width : 0;
  const scale = measured && originalBounds?.length === 1 ? originalBounds[0].width / measured : 1;
  return { ...base, lineHeight: 1, transform: `scaleX(${scale})`, transformOrigin: "top left", whiteSpace: original.includes("\n") ? "pre-wrap" as const : "pre" as const };
}

/** The page keeps drawing an existing annotation until its appearance changes. */
function isAnnotationRedrawn(item: PdfEditorObject) {
  const { action, color, text } = item.payload;
  return action === "delete" || color !== undefined || (text !== undefined && item.payload.annotation_type === "FreeText");
}

export function hiddenAnnotations(objects: PdfEditorObject[]) {
  return objects.filter((item) => item.type === "edit_annotation" && isAnnotationRedrawn(item)).map((item) => item.payload.xref).join(",");
}

function AnnotationPreview({ item, bounds, zoom }: { item: PdfEditorObject; bounds: PdfBounds; zoom: number }) {
  const original = item.payload.original as PdfAnnotation;
  const color = String(item.payload.color ?? original.color ?? "#000000");
  const fill = original.fill || "none";
  const strokeWidth = original.stroke_width * zoom;
  const width = bounds.width * zoom;
  const height = bounds.height * zoom;
  const drawing = { stroke: color, strokeWidth, opacity: original.opacity };
  switch (original.type) {
    case "Highlight": case "Underline": case "StrikeOut": case "Squiggly":
      return <>{(original.rects || []).map((rect, index) => <i key={index} className="mark-line" style={{
        left: (rect.x - bounds.x) * zoom, width: rect.width * zoom, background: color, opacity: original.opacity,
        top: (rect.y - bounds.y + (original.type === "Highlight" ? 0 : original.type === "StrikeOut" ? rect.height / 2 : rect.height)) * zoom,
        height: original.type === "Highlight" ? rect.height * zoom : Math.max(1, zoom),
      }} />)}</>;
    case "FreeText": return <span className="free-text-preview" style={{ color, background: original.fill || undefined, fontSize: (original.font_size || 12) * zoom }}>{String(item.payload.text ?? original.text)}</span>;
    case "Text": return <span className="note-preview" style={{ background: color }}><MessageSquare size={Math.min(width, height) * 0.7} /></span>;
    case "Square": return <svg className="object-svg" width={width} height={height}><rect x={strokeWidth} y={strokeWidth} width={Math.max(0, width - 2 * strokeWidth)} height={Math.max(0, height - 2 * strokeWidth)} fill={fill} {...drawing} /></svg>;
    case "Circle": return <svg className="object-svg" width={width} height={height}><ellipse cx={width / 2} cy={height / 2} rx={Math.max(0, width / 2 - strokeWidth)} ry={Math.max(0, height / 2 - strokeWidth)} fill={fill} {...drawing} /></svg>;
    default: return <svg className="object-svg" width={width} height={height}>{(original.strokes || []).map((stroke, index) => {
      const points = stroke.map(([x, y]) => `${(x - bounds.x) * zoom},${(y - bounds.y) * zoom}`).join(" ");
      return original.type === "Polygon" ? <polygon key={index} points={points} fill={fill} {...drawing} /> : <polyline key={index} points={points} fill="none" strokeLinecap="round" strokeLinejoin="round" {...drawing} />;
    })}</svg>;
  }
}

/** An existing image only needs drawing once it differs from the page below. */
export function isImageEdited(item: PdfEditorObject) {
  return item.payload.action !== "move" || !sameBounds(item.bounds, item.payload.original_bounds as PdfBounds);
}

export function ObjectView({ item, bounds, zoom, fontSource, pageDocument, pageIndex }: {
  item: PdfEditorObject; bounds: PdfBounds; zoom: number; fontSource?: FontSource; pageDocument: PDFDocumentProxy | null; pageIndex: number;
}): ReactNode {
  const width = bounds.width * zoom;
  const height = bounds.height * zoom;
  const color = item.style.color || "#172033";
  const strokeWidth = (item.style.stroke_width || 1.5) * zoom;
  switch (item.type) {
    case "edit_text": {
      if (!isTextEdited(item)) return null;
      const runs = item.payload.runs as Array<{ text: string }> | undefined;
      return Array.isArray(runs) && runs.map((run) => run.text || "").join("") === String(item.payload.text || "")
        ? <RichTextPreview runs={runs} zoom={zoom} align={item.style.align} fontSource={fontSource} placement={linePlacement(item, zoom)} />
        : <span style={editedLineStyle(item, zoom)}>{String(item.payload.text || "")}</span>;
    }
    case "text": return <span style={textStyle(item, zoom)}>{String(item.payload.text || "")}</span>;
    case "stamp": return <span className="stamp-preview" style={{ ...textStyle(item, zoom), height: "100%", border: item.payload.border ? `${strokeWidth}px solid ${color}` : undefined }}>{String(item.payload.text || "")}</span>;
    case "image":
    case "signature_visual": return <AssetImage path={String(item.payload.path || "")} contain={item.payload.keep_proportion !== false} />;
    case "edit_image":
      if (item.payload.action === "delete") return <span className="image-deleted"><ImageOff size={18} /></span>;
      if (item.payload.action === "replace") return <AssetImage path={String(item.payload.path || "")} contain={item.payload.keep_proportion !== false} />;
      return isImageEdited(item) ? <PageRegion document={pageDocument} pageIndex={pageIndex} bounds={item.payload.original_bounds as PdfBounds} /> : null;
    case "edit_annotation": return isAnnotationRedrawn(item) && item.payload.action !== "delete" ? <AnnotationPreview item={item} bounds={bounds} zoom={zoom} /> : null;
    case "ink": {
      const map = mapFromOriginal(item, bounds);
      const points = ((item.payload.points as Point[] | undefined) || []).map(map.point);
      return <svg className="object-svg" width={width} height={height}><polyline points={points.map(([x, y]) => `${x * zoom},${y * zoom}`).join(" ")} fill="none" stroke={color} strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" /></svg>;
    }
    case "shape": {
      const kind = String(item.payload.shape || "rectangle");
      const fill = item.style.filled ? item.style.fill || "#ffffff" : "none";
      const [x1, x2] = item.payload.flip_x ? [width, 0] : [0, width];
      const [y1, y2] = item.payload.flip_y ? [height, 0] : [0, height];
      const angle = Math.atan2(y2 - y1, x2 - x1);
      const head = Math.max(8 * zoom, strokeWidth * 4);
      const wing = (offset: number) => `${x2 - head * Math.cos(angle + offset)},${y2 - head * Math.sin(angle + offset)}`;
      return <svg className="object-svg" width={width} height={height}>
        {kind === "ellipse" ? <ellipse cx={width / 2} cy={height / 2} rx={width / 2} ry={height / 2} fill={fill} stroke={color} strokeWidth={strokeWidth} />
          : kind === "line" || kind === "arrow" ? <><line x1={x1} y1={y1} x2={x2} y2={y2} stroke={color} strokeWidth={strokeWidth} />{kind === "arrow" && <polygon points={`${x2},${y2} ${wing(0.4)} ${wing(-0.4)}`} fill={color} />}</>
            : <rect width={width} height={height} fill={fill} stroke={color} strokeWidth={strokeWidth} />}
      </svg>;
    }
    case "highlight":
    case "underline":
    case "strikeout": {
      const map = mapFromOriginal(item, bounds);
      const rects = (item.payload.rects as PdfBounds[] | undefined)?.map(map.rect) || [{ x: 0, y: 0, width: bounds.width, height: bounds.height }];
      const line = Math.max(1, zoom);
      return rects.map((rect, index) => <i key={index} className="mark-line" style={{
        left: rect.x * zoom, width: rect.width * zoom, background: color,
        top: (rect.y + (item.type === "underline" ? rect.height : item.type === "strikeout" ? rect.height / 2 : 0)) * zoom,
        height: item.type === "highlight" ? rect.height * zoom : line,
      }} />);
    }
    case "note": return <MessageSquare size={20} />;
    case "link": return <span className="link-preview"><Link size={12} />{String(item.payload.url || "")}</span>;
    case "form_field": return <span className="form-preview">{String(item.payload.value || item.payload.name || "")}</span>;
    default: return null;
  }
}
