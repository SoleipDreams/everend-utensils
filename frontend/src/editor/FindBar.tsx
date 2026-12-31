import { useEffect, useRef } from "react";
import { ChevronDown, ChevronUp, X } from "lucide-react";
import type { EditorLabels } from "./labels";

export function FindBar({ query, replacement, count, current, onQuery, onReplacement, onStep, onReplace, onReplaceAll, onClose, focusKey, labels: c }: {
  query: string; replacement: string; count: number; current: number; onQuery: (value: string) => void; onReplacement: (value: string) => void;
  onStep: (direction: 1 | -1) => void; onReplace: () => void; onReplaceAll: () => void; onClose: () => void; focusKey: number; labels: EditorLabels;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); input.current?.select(); }, [focusKey]);
  return <div className="editor-find-bar" role="search" onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); onClose(); } }}>
    <input ref={input} type="text" aria-label={c.findPlaceholder} placeholder={c.findPlaceholder} value={query} onChange={(event) => onQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); onStep(event.shiftKey ? -1 : 1); } }} />
    <span className="find-count" aria-live="polite">{query.trim() ? (count ? `${current + 1} / ${count}` : c.noResults) : ""}</span>
    <button className="icon-button" onClick={() => onStep(-1)} disabled={!count} title={`${c.previous} (Shift+Enter)`} aria-label={c.previous}><ChevronUp size={16} /></button>
    <button className="icon-button" onClick={() => onStep(1)} disabled={!count} title={`${c.next} (Enter)`} aria-label={c.next}><ChevronDown size={16} /></button>
    <input type="text" aria-label={c.replacePlaceholder} placeholder={c.replacePlaceholder} value={replacement} onChange={(event) => onReplacement(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); onReplace(); } }} />
    <button className="secondary-button compact" onClick={onReplace} disabled={!count}>{c.replace}</button>
    <button className="secondary-button compact" onClick={onReplaceAll} disabled={!count}>{c.replaceAll}</button>
    <button className="icon-button" onClick={onClose} title={`${c.close} (Esc)`} aria-label={c.close}><X size={16} /></button>
  </div>;
}
