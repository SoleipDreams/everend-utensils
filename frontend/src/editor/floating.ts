import { useEffect, useLayoutEffect, type RefObject } from "react";

/** Space between the tool and the edge of the visible area, or the text. */
const EDGE = 8;
/** Above the text there is also the handle to move it. */
const HANDLE = 30;

type Box = { left: number; top: number; right: number; bottom: number };

/** Next to the anchor and always inside the area: above it, below it or, without room, away from the caret. */
export function floatingPlace(anchor: Box, size: { width: number; height: number }, area: Box, caret?: Box): { left: number; top: number } {
  const left = Math.max(area.left + EDGE, Math.min(anchor.left, area.right - size.width - EDGE));
  const above = anchor.top - HANDLE - size.height;
  if (above >= area.top + EDGE) return { left, top: Math.min(above, area.bottom - size.height - EDGE) };
  const below = anchor.bottom + EDGE + 4;
  if (below + size.height + EDGE <= area.bottom) return { left, top: Math.max(area.top + EDGE, below) };
  const upper = caret && caret.top < (area.top + area.bottom) / 2;
  return { left, top: upper ? area.bottom - size.height - EDGE : area.top + EDGE };
}

function caretBox(anchor: Element): Box | undefined {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !anchor.contains(selection.focusNode)) return undefined;
  const box = selection.getRangeAt(0).getBoundingClientRect?.();
  return box && box.height ? box : undefined;
}

/** Keep a tool next to something of the page while it scrolls, grows or changes its zoom. */
export function useFloating(tool: RefObject<HTMLElement>, area: RefObject<HTMLElement>, anchor: () => Element | null | undefined) {
  const place = () => {
    const [target, container] = [anchor(), area.current];
    if (!tool.current || !container) return;
    if (!target) { tool.current.style.visibility = "hidden"; return; }
    const [box, visible] = [target.getBoundingClientRect(), container.getBoundingClientRect()];
    const away = box.bottom < visible.top || box.top > visible.bottom || box.right < visible.left || box.left > visible.right;
    const { left, top } = floatingPlace(box, tool.current.getBoundingClientRect(), visible, caretBox(target));
    Object.assign(tool.current.style, { left: `${left}px`, top: `${top}px`, visibility: away ? "hidden" : "" });
  };
  // The text can change its size with any drawing, and measuring is cheap.
  useLayoutEffect(place);
  useEffect(() => {
    const container = area.current;
    container?.addEventListener("scroll", place);
    window.addEventListener("resize", place);
    return () => { container?.removeEventListener("scroll", place); window.removeEventListener("resize", place); };
  });
}
