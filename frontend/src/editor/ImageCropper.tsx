import { useRef, type PointerEvent } from "react";
import { screenToPageDelta } from "./geometry";
import { croppedArea, dragCrop, type Sides } from "./imageEdits";
import type { PdfBounds } from "./types";

const HANDLES = ["n", "e", "s", "w", "nw", "ne", "sw", "se"];
export type CropDraft = { id: string; sides: Sides; area: PdfBounds };

/** Handles over the picture. The same sides can be typed in the panel, for those who do not use a pointer. */
export function ImageCropper({ draft, rotation, pageRotation, zoom, onChange }: { draft: CropDraft; rotation: number; pageRotation: number; zoom: number; onChange: (sides: Sides) => void }) {
  const start = useRef<{ x: number; y: number; handle: string; sides: Sides } | null>(null);
  const kept = croppedArea(draft.area, draft.sides);
  const place = (area: PdfBounds) => ({ left: area.x * zoom, top: area.y * zoom, width: area.width * zoom, height: area.height * zoom });
  const begin = (event: PointerEvent<HTMLElement>, handle: string) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    start.current = { x: event.clientX, y: event.clientY, handle, sides: draft.sides };
  };
  const move = (event: PointerEvent<HTMLElement>) => {
    event.stopPropagation();
    const from = start.current;
    if (from) onChange(dragCrop(from.sides, from.handle, screenToPageDelta(event.clientX - from.x, event.clientY - from.y, pageRotation, zoom), draft.area, rotation));
  };
  const end = (event: PointerEvent<HTMLElement>) => { event.stopPropagation(); start.current = null; };
  return <div className="image-cropper" style={place(draft.area)} onPointerDown={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
    <div className="image-crop-kept" style={{ ...place(kept), left: (kept.x - draft.area.x) * zoom, top: (kept.y - draft.area.y) * zoom }}>
      {HANDLES.map((handle) => <span key={handle} className={`resize-handle ${handle}`} data-crop={handle} onPointerDown={(event) => begin(event, handle)} onPointerMove={move} onPointerUp={end} onPointerCancel={end} />)}
    </div>
  </div>;
}
