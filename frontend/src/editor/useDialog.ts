import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [href], [tabindex]:not([tabindex="-1"])';

/** Keyboard behaviour of a modal window: the focus enters, stays inside and goes back, and Escape closes it. */
export function useDialog<T extends HTMLElement>(onClose: () => void): RefObject<T> {
  const ref = useRef<T>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const dialog = ref.current;
    const before = window.document.activeElement as HTMLElement | null;
    dialog?.focus({ preventScroll: true });
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close.current(); return; }
      if (event.key !== "Tab" || !dialog) return;
      const items = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((item) => !item.closest("details:not([open])") || item.tagName === "SUMMARY");
      if (!items.length) { event.preventDefault(); return; }
      const [first, last] = [items[0], items[items.length - 1]];
      const current = window.document.activeElement;
      const outside = !dialog.contains(current);
      if (event.shiftKey ? current === first || current === dialog || outside : current === last || outside) { event.preventDefault(); (event.shiftKey ? last : first).focus(); }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => { window.removeEventListener("keydown", onKeyDown, true); if (before?.isConnected) before.focus({ preventScroll: true }); };
  }, []);
  return ref;
}
