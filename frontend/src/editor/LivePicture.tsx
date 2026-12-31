import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import { TriangleAlert } from "lucide-react";
import { warningText, type ExportWarning } from "./ExportWarnings";
import { useFloating } from "./floating";
import type { EditorLabels } from "./labels";
import type { PagePicture } from "./livePreview";
import type { PdfBounds } from "./types";
import "./textTools.css";

/** The picture is already decoded, so the same element is moved into the page instead of loading it again. */
export function LivePicture({ picture }: { picture: PagePicture }) {
  const host = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { picture.image.alt = ""; host.current?.replaceChildren(picture.image); }, [picture]);
  return <div ref={host} className="live-picture" aria-hidden="true" />;
}

/** The edges of a picture can be drawn a little outside of it. */
const EDGE = 2;

/** Shows the original page again where the picture is out of date. */
export function OriginalRegion({ stage, bounds, zoom }: { stage: RefObject<HTMLElement>; bounds: PdfBounds; zoom: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { x, y, width, height } = { x: bounds.x - EDGE, y: bounds.y - EDGE, width: bounds.width + 2 * EDGE, height: bounds.height + 2 * EDGE };
  useLayoutEffect(() => {
    const source = stage.current?.querySelector<HTMLCanvasElement>(".pdf-canvas-host canvas");
    const context = source?.width && canvas.current ? canvas.current.getContext("2d") : null;
    if (!source || !context || !canvas.current) return;
    const scale = source.width / source.clientWidth * zoom || zoom;
    canvas.current.width = Math.max(1, Math.round(width * scale));
    canvas.current.height = Math.max(1, Math.round(height * scale));
    context.drawImage(source, x * scale, y * scale, width * scale, height * scale, 0, 0, canvas.current.width, canvas.current.height);
  }, [stage, x, y, width, height, zoom]);
  return <canvas ref={canvas} className="original-region" style={{ left: x * zoom, top: y * zoom, width: width * zoom, height: height * zoom }} />;
}

/** A mark next to what the engine had to adjust. The reason opens on it. */
export function WarningMark({ warnings, bounds, zoom, rotation, labels: c }: { warnings: ExportWarning[]; bounds: PdfBounds; zoom: number; rotation: number; labels: EditorLabels }) {
  const [open, setOpen] = useState(false);
  const mark = useRef<HTMLButtonElement>(null);
  const reasons = [...new Set(warnings.map((warning) => warningText(warning, c)))];
  const text = reasons.join(" ");
  return <>
    <button ref={mark} type="button" className="warning-mark" style={{ left: (bounds.x + bounds.width) * zoom, top: bounds.y * zoom, transform: `translate(-30%, -70%) rotate(${-rotation}deg)` }} aria-label={`${c.adjustedHere}: ${text}`} aria-expanded={open}
      // The text goes on being edited while its warning is read.
      onMouseDown={(event) => event.preventDefault()} onPointerDown={(event) => event.stopPropagation()} onPointerUp={(event) => event.stopPropagation()}
      onPointerEnter={() => setOpen(true)} onPointerLeave={() => setOpen(false)} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}
      onClick={() => setOpen(true)} onKeyDown={(event) => { if (event.key === "Escape" && open) { event.stopPropagation(); setOpen(false); } }}><TriangleAlert size={13} /></button>
    {open && mark.current && createPortal(<WarningBubble mark={mark.current} reasons={reasons} />, mark.current.closest(".pdf-editor-shell") || window.document.body)}
  </>;
}

function WarningBubble({ mark, reasons }: { mark: HTMLElement; reasons: string[] }) {
  const bubble = useRef<HTMLDivElement>(null);
  const area = useRef<HTMLElement>(mark.closest<HTMLElement>(".pdf-page-workspace"));
  useFloating(bubble, area, () => mark);
  return <div ref={bubble} className="warning-bubble" role="tooltip">{reasons.map((reason) => <p key={reason}>{reason}</p>)}</div>;
}
