import { useSyncExternalStore } from "react";
import type { TextRun } from "./textEdits";
import type { TextFormat } from "./textFormat";

/** The paragraph that has the caret, for the tools that act on it from outside the page. */
export type ActiveText = {
  id: string;
  /** Changes with the selection and with every edit. */
  format: TextFormat;
  /** Change the selected characters or, without a selection, all of them. The caret stays where it was. */
  apply: (change: (runs: TextRun[], from: number, to: number) => TextRun[]) => void;
  focus: () => void;
  /** Accept the text, as a click outside does. */
  leave: () => void;
};

/** Going to a tool with this attribute does not close the paragraph. */
export const KEEPS_TEXT = "data-keeps-text";

let current: ActiveText | null = null;
const listeners = new Set<() => void>();

export function setActiveText(next: ActiveText | null) { current = next; listeners.forEach((listener) => listener()); }
/** A paragraph that closes after another one opened does not take its place. */
export function clearActiveText(id: string) { if (current?.id === id) setActiveText(null); }

export function useActiveText() {
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; }, () => current);
}
