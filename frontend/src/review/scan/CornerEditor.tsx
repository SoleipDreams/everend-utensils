import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { ScanCopy } from "./copy";
import { moveCorner, type Point } from "./logic";

type Props = { picture: string; width: number; height: number; corners: Point[]; copy: ScanCopy; onChange: (corners: Point[]) => void };

/** The four corners over the photo: they are dragged with the mouse or a finger, or moved with the arrow keys. */
export default function CornerEditor({ picture, width, height, corners, copy, onChange }: Props) {
  const area = useRef<HTMLDivElement>(null);
  const dragging = useRef<number | null>(null);
  const [draft, setDraft] = useState<Point[] | null>(null);
  const shown = draft ?? corners;
  const latest = useRef(shown);
  latest.current = shown;

  const place = (event: PointerEvent, index: number) => {
    const box = area.current?.getBoundingClientRect();
    if (!box?.width || !box.height) return;
    const next = moveCorner(latest.current, index, [(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height]);
    latest.current = next;
    setDraft(next);
  };
  const end = () => {
    if (dragging.current === null) return;
    dragging.current = null;
    setDraft(null);
    onChange(latest.current);
  };
  const press = (event: KeyboardEvent, index: number) => {
    const step = event.shiftKey ? 0.02 : 0.003;
    const change: Record<string, Point> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const by = change[event.key];
    if (!by) return;
    event.preventDefault();
    onChange(moveCorner(corners, index, [corners[index][0] + by[0], corners[index][1] + by[1]]));
  };

  return <div className="scan-corners" ref={area} style={{ aspectRatio: `${width} / ${height}`, maxWidth: `min(100%, ${Math.round(480 * width / height)}px)` }}>
    <img src={picture} alt={copy.original} draggable={false} />
    <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
      <path className="scan-outside" fillRule="evenodd" d={`M0 0H1V1H0Z M${shown.map((corner) => corner.join(" ")).join("L")}Z`} />
      <polygon points={shown.map((corner) => corner.join(",")).join(" ")} vectorEffect="non-scaling-stroke" />
    </svg>
    {shown.map(([x, y], index) => <button
      type="button" key={index} className="scan-corner" style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
      aria-label={`${copy.corners[index]}: ${Math.round(x * 100)} %, ${Math.round(y * 100)} %`} aria-describedby="scan-corner-hint"
      onKeyDown={(event) => press(event, index)}
      onPointerDown={(event) => { if (event.button) return; dragging.current = index; event.currentTarget.setPointerCapture?.(event.pointerId); }}
      onPointerMove={(event) => { if (dragging.current === index) place(event, index); }}
      onPointerUp={end} onPointerCancel={end}
    />)}
  </div>;
}
