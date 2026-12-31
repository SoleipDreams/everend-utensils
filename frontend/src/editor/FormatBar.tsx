import { useEffect, useRef, useState, type RefObject } from "react";
import { AlignCenter, AlignJustify, AlignLeft, AlignRight, Bold, Italic } from "lucide-react";
import { KEEPS_TEXT, useActiveText } from "./activeText";
import { useFloating } from "./floating";
import type { EditorLabels } from "./labels";
import { fontChoices, formatRuns, hexColor, MAX_SIZE, MIN_SIZE, objectChanges, objectFormat, styleChanges, type Alignment, type FormatChange } from "./textFormat";
import type { TextRun } from "./textEdits";
import type { PdfEditorObject, PdfPageDescriptor } from "./types";
import "./textTools.css";

const SIZES = [8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 36, 48, 72];

/** The size is applied when it is complete, so that typing "12" does not pass through "1". */
function SizeInput({ value, label, onSize, onDone }: { value: number | null; label: string; onSize: (size: number) => void; onDone: () => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const discarded = useRef(false);
  const apply = () => {
    if (discarded.current) { discarded.current = false; setDraft(null); return; }
    const size = Number(draft?.replace(",", "."));
    if (draft !== null && size >= MIN_SIZE && size <= MAX_SIZE && size !== value) onSize(Math.round(size * 100) / 100);
    setDraft(null);
  };
  return <>
    <input className="format-size" list="format-sizes" inputMode="decimal" aria-label={label} title={label} value={draft ?? (value === null ? "" : String(value))} onFocus={(event) => event.target.select()} onChange={(event) => setDraft(event.target.value)} onBlur={apply}
      onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); apply(); onDone(); } else if (event.key === "Escape") discarded.current = true; }} />
    <datalist id="format-sizes">{SIZES.map((size) => <option key={size} value={size} />)}</datalist>
  </>;
}

/** Format of the selected characters or, without a selection, of the whole paragraph. */
export function FormatBar({ object, page, area, onChange, labels: c }: {
  object: PdfEditorObject; page?: PdfPageDescriptor; area: RefObject<HTMLElement>; labels: EditorLabels; onChange: (changes: Partial<PdfEditorObject>, field: string) => void;
}) {
  const bar = useRef<HTMLDivElement>(null);
  const active = useActiveText();
  const text = active?.id === object.id ? active : null;
  useFloating(bar, area, () => area.current?.querySelector(".editor-object.selected"));
  const format = text?.format || objectFormat(object);
  const align = object.style.align || "left";
  const fonts = fontChoices(object.type === "edit_text" ? page : undefined);
  const known = format.family !== null && [...fonts.page, ...fonts.common].includes(format.family);

  const apply = (change: FormatChange) => {
    if (text) text.apply((runs, from, to) => formatRuns(runs, from, to, change, page, object.payload.original_runs as TextRun[] | undefined));
    else onChange(objectChanges(object, change, page), `format-${Object.keys(change).join()}`);
  };
  const back = () => text?.focus();
  const applyRef = useRef(apply);
  applyRef.current = apply;

  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (event.key === "F10" && event.altKey) { event.preventDefault(); bar.current?.querySelector<HTMLElement>("select")?.focus(); return; }
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      // Other fields of the window keep their own shortcuts.
      if (target.matches?.("input, textarea, select") && !bar.current?.contains(target)) return;
      const key = event.key.toLowerCase();
      if (key !== "b" && key !== "i") return;
      event.preventDefault();
      applyRef.current(key === "b" ? { bold: !formatRef.current.bold } : { italic: !formatRef.current.italic });
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, []);
  const formatRef = useRef(format);
  formatRef.current = format;

  const alignments: Array<[Alignment, string, typeof AlignLeft]> = [["left", c.left, AlignLeft], ["center", c.center, AlignCenter], ["right", c.right, AlignRight]];
  if (object.type === "edit_text") alignments.push(["justify", c.justify, AlignJustify]);

  return <div ref={bar} className="format-bar" role="toolbar" aria-label={c.formatBar} {...{ [KEEPS_TEXT]: "" }}
    // A click on a button must not take the selection away from the text.
    onMouseDown={(event) => { if (!(event.target as HTMLElement).closest("select, input")) event.preventDefault(); }}
    onKeyDown={(event) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); if (text) back(); else (event.target as HTMLElement).blur(); } }}
    onBlur={(event) => {
      const next = event.relatedTarget as Element | null;
      // Another window, or a list that the system draws, is not a click outside.
      if (!text || !document.hasFocus() || next?.closest(`[${KEEPS_TEXT}], .inline-rich-editor`)) return;
      text.leave();
    }}>
    <select className="format-font" aria-label={c.font} title={c.font} value={format.family ?? ""} onChange={(event) => { apply({ family: event.target.value }); back(); }}>
      {format.family === null && <option value="" disabled>{c.severalFonts}</option>}
      {format.family !== null && !known && <option value={format.family}>{/^Type3/.test(format.family) ? c.originalFont : format.family}</option>}
      {fonts.page.length > 0 && <optgroup label={c.pageFonts}>{fonts.page.map((family) => <option key={family}>{family}</option>)}</optgroup>}
      <optgroup label={c.commonFonts}>{fonts.common.map((family) => <option key={family}>{family}</option>)}</optgroup>
    </select>
    <SizeInput value={format.size} label={c.fontSize} onSize={(size) => apply({ size })} onDone={back} />
    <input type="color" aria-label={c.color} title={c.color} value={hexColor(format.color ?? 0)} onChange={(event) => apply({ color: parseInt(event.target.value.slice(1), 16) })} />
    <i />
    <button type="button" className="icon-button" aria-pressed={format.bold} title={`${c.bold} (Ctrl+B)`} aria-label={c.bold} onClick={() => apply({ bold: !format.bold })}><Bold size={16} /></button>
    <button type="button" className="icon-button" aria-pressed={format.italic} title={`${c.italic} (Ctrl+I)`} aria-label={c.italic} onClick={() => apply({ italic: !format.italic })}><Italic size={16} /></button>
    <i />
    {alignments.map(([value, label, Icon]) => <button type="button" key={value} className="icon-button" aria-pressed={align === value} title={`${c.alignment}: ${label}`} aria-label={`${c.alignment}: ${label}`} onClick={() => onChange(styleChanges(object, { align: value }), "align")}><Icon size={16} /></button>)}
  </div>;
}
