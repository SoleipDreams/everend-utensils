import { useEffect, useRef } from "react";
import { CaseSensitive, ChevronDown, ChevronUp, ListChecks, WholeWord, X } from "lucide-react";
import type { EditorLabels } from "./labels";
import type { FindOptions } from "./textEdits";

export function FindBar({ query, replacement, count, current, onQuery, onReplacement, onStep, onReplace, onReplaceAll, onClose, focusKey, options, onOptions, reviewOpen, onReview, accepted, labels: c }: {
  options: FindOptions; onOptions: (options: FindOptions) => void; reviewOpen: boolean; onReview: () => void; accepted: number;
  query: string; replacement: string; count: number; current: number; onQuery: (value: string) => void; onReplacement: (value: string) => void;
  onStep: (direction: 1 | -1) => void; onReplace: () => void; onReplaceAll: () => void; onClose: () => void; focusKey: number; labels: EditorLabels;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); input.current?.select(); }, [focusKey]);
  return <div className="editor-find-bar" role="search" onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); onClose(); } }}>
    <input ref={input} type="text" aria-label={c.findPlaceholder} placeholder={c.findPlaceholder} value={query} onChange={(event) => onQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); onStep(event.shiftKey ? -1 : 1); } }} />
    <button className="icon-button find-option" aria-pressed={Boolean(options.matchCase)} onClick={() => onOptions({ ...options, matchCase: !options.matchCase })} title={c.matchCase} aria-label={c.matchCase}><CaseSensitive size={18} /></button>
    <button className="icon-button find-option" aria-pressed={Boolean(options.wholeWord)} onClick={() => onOptions({ ...options, wholeWord: !options.wholeWord })} title={c.wholeWord} aria-label={c.wholeWord}><WholeWord size={18} /></button>
    <span className="find-count" aria-live="polite">{query.trim() ? (count ? `${current + 1} / ${count}` : c.noResults) : ""}</span>
    <button className="icon-button" onClick={() => onStep(-1)} disabled={!count} title={`${c.previous} (Shift+Enter)`} aria-label={c.previous}><ChevronUp size={16} /></button>
    <button className="icon-button" onClick={() => onStep(1)} disabled={!count} title={`${c.next} (Enter)`} aria-label={c.next}><ChevronDown size={16} /></button>
    <input type="text" aria-label={c.replacePlaceholder} placeholder={c.replacePlaceholder} value={replacement} onChange={(event) => onReplacement(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); onReplace(); } }} />
    <button className="secondary-button compact" onClick={onReplace} disabled={!count}>{c.replace}</button>
    <button className="secondary-button compact" onClick={onReplaceAll} disabled={!accepted}>{accepted === count ? c.replaceAll : c.replaceCount.replace("{count}", String(accepted))}</button>
    <button className="secondary-button compact find-option" aria-expanded={reviewOpen} aria-pressed={reviewOpen} onClick={onReview} disabled={!count}><ListChecks size={16} />{c.reviewMatches}</button>
    <button className="icon-button" onClick={onClose} title={`${c.close} (Esc)`} aria-label={c.close}><X size={16} /></button>
  </div>;
}
