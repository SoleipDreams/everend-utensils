import { useEffect, useRef, type CSSProperties, type KeyboardEvent } from "react";
import type { PdfEditorObject } from "./types";
import { requestBridge } from "../bridge";
import { clearActiveText, KEEPS_TEXT, setActiveText, type ActiveText } from "./activeText";
import { formatOf, sameLook } from "./textFormat";
import { offsetOf, readText, textPosition } from "./textDom";
import type { TextRun } from "./textEdits";

export type FontSource = { path: string; pageIndex: number; password: string; cacheKey: string };
const loadedFonts = new Set<string>();
/** How the user leaves a paragraph from the keyboard. */
export type EditingExit = "cancel" | "accept" | "next" | "previous";

type FontListener = (fonts: string[]) => void;
const fontListeners = new Set<FontListener>();
const reportedFonts = new Set<string>();
/** The browser draws these with an equivalent font, so the preview does not change without the original. */
const EQUIVALENT_FONTS = /helvetica|arial|times|courier|calibri/i;

/** Tells which fonts could not be loaded, once per font while the editor is open. */
export function watchFontFailures(listener: FontListener) {
  fontListeners.add(listener);
  return () => { fontListeners.delete(listener); reportedFonts.clear(); };
}

function reportFonts(source: FontSource, failed: Array<{ xref: number; name: string }>) {
  const fresh = failed.filter(({ xref }) => !reportedFonts.has(embeddedFamily(source, xref)));
  if (!fresh.length || !fontListeners.size) return;
  fresh.forEach(({ xref }) => reportedFonts.add(embeddedFamily(source, xref)));
  const names = [...new Set(fresh.map(({ name }) => name))];
  fontListeners.forEach((listener) => listener(names));
}

function embeddedFamily(source: FontSource, xref: number) {
  let hash = 2166136261;
  for (const character of source.cacheKey) hash = Math.imul(hash ^ character.charCodeAt(0), 16777619);
  return `everend-${(hash >>> 0).toString(36)}-${xref}`;
}

function runStyle(run: TextRun, zoom: number, source?: FontSource) {
  const fallback = /cour/i.test(run.font || "") ? "Courier New, monospace" : /times/i.test(run.font || "") ? "Times New Roman, serif" : /arialnarrow/i.test(run.font || "") ? "Arial Narrow, Arial, sans-serif" : /calibri/i.test(run.font || "") ? "Calibri, Arial, sans-serif" : "Arial, sans-serif";
  return {
    fontFamily: source && run.font_xref ? `"${embeddedFamily(source, run.font_xref)}", ${fallback}` : fallback,
    fontSize: `${(run.size || 11) * zoom}px`,
    fontWeight: (run.flags || 0) & 16 ? "bold" : "normal",
    fontStyle: ((run.flags || 0) & 2 ? "italic" : "normal") as "italic" | "normal",
    color: `#${(run.color || 0).toString(16).padStart(6, "0")}`,
    ...(run.script ? { verticalAlign: run.script, lineHeight: 0 } : {}),
  };
}

function useEmbeddedFonts(runs: TextRun[], fontSource?: FontSource) {
  const xrefKey = [...new Set(runs.map((run) => run.font_xref).filter((xref): xref is number => typeof xref === "number"))].join(",");
  useEffect(() => {
    if (!fontSource || typeof FontFace === "undefined" || !document.fonts) return;
    const xrefs = xrefKey.split(",").filter(Boolean).map(Number).filter((xref) => !loadedFonts.has(embeddedFamily(fontSource, xref)));
    if (!xrefs.length) return;
    const named = (list: number[]) => list.map((xref) => ({ xref, name: (runs.find((run) => run.font_xref === xref)?.font || "?").replace(/^[A-Z]{6}\+/, "") }));
    void requestBridge("extract_pdf_fonts", { input_file: fontSource.path, page_index: fontSource.pageIndex, password: fontSource.password, xrefs })
      .then(async (response) => {
        if (!response.ok || !Array.isArray(response.fonts)) throw new Error(String(response.reason || "extract_pdf_fonts"));
        const received = new Set((response.fonts as Array<{ xref: number }>).map((item) => item.xref));
        const failed = named(xrefs.filter((xref) => !received.has(xref))).filter(({ name }) => !EQUIVALENT_FONTS.test(name));
        for (const item of response.fonts as Array<{ xref: number; data: string }>) {
          const family = embeddedFamily(fontSource, item.xref);
          if (loadedFonts.has(family) || typeof item.data !== "string") continue;
          try {
            const binary = atob(item.data);
            const bytes = new Uint8Array(binary.length);
            for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
            const flags = runs.find((run) => run.font_xref === item.xref)?.flags || 0;
            const face = new FontFace(family, bytes.buffer, { weight: flags & 16 ? "700" : "400", style: flags & 2 ? "italic" : "normal" });
            await face.load();
            document.fonts.add(face);
            loadedFonts.add(family);
          } catch { failed.push(...named([item.xref])); }
        }
        reportFonts(fontSource, failed);
      // The preview keeps a similar font. Export still validates the original fonts independently.
      }).catch(() => reportFonts(fontSource, named(xrefs)));
  }, [fontSource?.path, fontSource?.pageIndex, fontSource?.password, fontSource?.cacheKey, xrefKey]);
}

export function RichTextPreview({ runs, zoom, align, fontSource, placement }: { placement?: CSSProperties; runs: TextRun[]; zoom: number; align?: "left" | "center" | "right" | "justify"; fontSource?: FontSource }) {
  useEmbeddedFonts(runs, fontSource);
  return <span style={{ display: "block", width: "100%", lineHeight: 1.1, overflowWrap: "break-word", textAlign: align || "left", fontSize: runs.length ? `${(runs[0].size || 11) * zoom}px` : undefined, ...placement }}>{runs.map((run, index) => <span key={index} style={{ lineHeight: "inherit", ...runStyle(run, zoom, fontSource) }}>{run.text}</span>)}</span>;
}

type Snapshot = { runs: TextRun[]; selection: [number, number] | null };
/** Letters typed closer together than this are undone together. */
const TYPING_PAUSE = 800;

/** Keep the browser's editable DOM stable while typing, so the caret and native undo survive. */
export function RichTextEditor({ object, zoom, label, onChange, onBlur, onExit, initialPoint, fontSource, placement, background }: {
  placement?: CSSProperties; background?: string;
  object: PdfEditorObject; zoom: number; label: string; initialPoint?: { x: number; y: number } | null; fontSource?: FontSource;
  onChange: (text: string, runs: TextRun[]) => void; onBlur: () => void; onExit?: (exit: EditingExit) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const savedRuns = object.payload.runs as TextRun[] | undefined;
  const text = String(object.payload.text || "");
  const initialRuns = useRef<TextRun[]>(savedRuns && savedRuns.map((run) => run.text).join("") === text ? savedRuns : [{ text, size: object.style.font_size, font: object.style.font_name }]);
  /** Selected characters. It outlives the focus, which goes to the format bar for a moment. */
  const selected = useRef<[number, number] | null>(null);
  /** The browser cannot undo a change of format, so from the first one on the steps are kept here. */
  const steps = useRef<{ past: Snapshot[]; now: Snapshot; future: Snapshot[]; typed: number } | null>(null);

  function draw(runs: TextRun[]) {
    const editor = ref.current;
    if (!editor) return;
    initialRuns.current = runs;
    editor.replaceChildren();
    runs.forEach((run, index) => {
      const span = document.createElement("span");
      span.dataset.run = String(index);
      span.textContent = run.text;
      Object.assign(span.style, runStyle(run, zoom, fontSource));
      editor.appendChild(span);
    });
    // The browser only shows an empty last line when something follows its break.
    if (runs.length && runs[runs.length - 1].text.endsWith("\n")) editor.lastChild!.appendChild(document.createElement("br"));
  }

  function select([from, to]: [number, number]) {
    const editor = ref.current;
    const selection = window.getSelection();
    if (!editor || !selection) return;
    const [start, end] = [textPosition(editor, from), textPosition(editor, to)];
    selection.setBaseAndExtent(start.node, start.offset, end.node, end.offset);
  }

  /** The browser hides a selection without focus, but the format bar still acts on it. */
  function holdSelection(hold: boolean) {
    if (typeof CSS === "undefined" || !CSS.highlights || typeof Highlight === "undefined") return;
    CSS.highlights.delete("held-text");
    const [editor, held] = [ref.current, selected.current];
    if (!hold || !editor || !held || held[0] === held[1]) return;
    const range = document.createRange();
    const [start, end] = [textPosition(editor, held[0]), textPosition(editor, held[1])];
    range.setStart(start.node, start.offset);
    range.setEnd(end.node, end.offset);
    CSS.highlights.set("held-text", new Highlight(range));
  }

  function publish(runs = readText(ref.current, initialRuns.current).runs) {
    const [from, to] = selected.current || [0, 0];
    // Without a selection the tools change the whole paragraph, so that is what they show.
    setActiveText({ id: object.id, format: from === to ? formatOf(runs) : formatOf(runs, from, to),
      // What the tools do depends on the last drawing, so they are looked up when they are used.
      apply: (change) => tools.current.apply(change), focus: () => tools.current.focus(), leave: () => tools.current.leave() });
  }

  function restore(step: Snapshot) {
    selected.current = step.selection;
    draw(step.runs);
    if (document.activeElement !== ref.current) holdSelection(true);
    else if (step.selection) select(step.selection);
    onChange(step.runs.map((run) => run.text).join(""), step.runs);
    publish(step.runs);
  }

  const tools = useRef({} as Pick<ActiveText, "apply" | "focus" | "leave">);
  tools.current = {
    apply(change) {
      const { runs } = readText(ref.current, initialRuns.current);
      const [from, to] = selected.current || [0, 0];
      const length = runs.reduce((total, run) => total + run.text.length, 0);
      const next = from === to ? change(runs, 0, length) : change(runs, from, to);
      if (sameLook(next, runs)) return;
      steps.current = { past: [...(steps.current?.past || []), { runs, selection: selected.current }], now: { runs: next, selection: selected.current }, future: [], typed: 0 };
      restore(steps.current.now);
    },
    focus() {
      ref.current?.focus({ preventScroll: true });
      if (selected.current) select(selected.current);
    },
    leave: onBlur,
  };

  function undo(back: boolean) {
    const kept = steps.current;
    const step = back ? kept?.past[kept.past.length - 1] : kept?.future[0];
    if (!kept || !step) return;
    steps.current = back ? { past: kept.past.slice(0, -1), now: step, future: [kept.now, ...kept.future], typed: 0 } : { past: [...kept.past, kept.now], now: step, future: kept.future.slice(1), typed: 0 };
    restore(step);
  }

  useEffect(() => {
    const follow = () => {
      const editor = ref.current;
      const selection = window.getSelection();
      if (!editor || document.activeElement !== editor || !selection?.anchorNode || !selection.focusNode || !editor.contains(selection.anchorNode) || !editor.contains(selection.focusNode)) return;
      const { runs, places } = readText(editor, initialRuns.current);
      const ends = [offsetOf(places, selection.anchorNode, selection.anchorOffset), offsetOf(places, selection.focusNode, selection.focusOffset)].sort((left, right) => left - right) as [number, number];
      selected.current = ends;
      publish(runs);
    };
    document.addEventListener("selectionchange", follow);
    return () => { document.removeEventListener("selectionchange", follow); clearActiveText(object.id); holdSelection(false); };
  }, []);

  useEffect(() => {
    const editor = ref.current;
    if (!editor) return;
    draw(initialRuns.current);
    editor.focus({ preventScroll: true });
    if (initialPoint && typeof document.caretRangeFromPoint === "function") {
      const caret = document.caretRangeFromPoint(initialPoint.x, initialPoint.y);
      if (caret && editor.contains(caret.startContainer)) {
        const selection = window.getSelection();
        selection?.removeAllRanges();
        selection?.addRange(caret);
      }
    } else if (!initialPoint) {
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.collapse(editor.firstChild?.firstChild || editor, 0);
      editor.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    }
    publish(initialRuns.current);
  }, []); // A new editing session mounts a new component.

  useEffect(() => {
    ref.current?.querySelectorAll<HTMLElement>("[data-run]").forEach((span) => {
      const run = initialRuns.current[Number(span.dataset.run)];
      if (run) Object.assign(span.style, runStyle(run, zoom, fontSource));
    });
  }, [zoom, fontSource?.cacheKey]);

  useEmbeddedFonts(initialRuns.current, fontSource);

  function collect() {
    const { runs, text: typed } = readText(ref.current, initialRuns.current);
    const kept = steps.current;
    if (kept) {
      const now = Date.now();
      steps.current = { past: now - kept.typed < TYPING_PAUSE ? kept.past : [...kept.past, kept.now], now: { runs, selection: selected.current }, future: [], typed: now };
    }
    onChange(typed, runs);
    publish(runs);
  }

  function handleKey(event: KeyboardEvent<HTMLDivElement>) {
    // While composing, for example in Japanese, these keys belong to the input method.
    if (event.nativeEvent.isComposing) return;
    const key = event.key.toLowerCase();
    if (steps.current && (event.ctrlKey || event.metaKey) && !event.altKey && (key === "z" || key === "y")) {
      event.preventDefault();
      undo(key === "z" && !event.shiftKey);
      return;
    }
    const exit: EditingExit | null = event.key === "Escape" ? "cancel"
      : event.key === "Enter" && (event.ctrlKey || event.metaKey) ? "accept"
        : event.key === "Tab" && !event.ctrlKey && !event.altKey ? (event.shiftKey ? "previous" : "next") : null;
    if (!exit) return;
    event.preventDefault();
    event.stopPropagation();
    onExit?.(exit);
  }

  /** Windows adds the space after the word, and typing over it would join two words. */
  function trimWord() {
    const selection = window.getSelection();
    if (selection && /\S\s+$/.test(selection.toString())) selection.modify?.("extend", "backward", "character");
  }

  return <div ref={ref} className={`inline-rich-editor ${placement?.width === undefined ? "" : "wider"}`} style={{ background, textAlign: object.style.align || "left", fontSize: `${(initialRuns.current[0]?.size || 11) * zoom}px`, ...placement }} contentEditable suppressContentEditableWarning role="textbox" aria-multiline="true" aria-label={label}
    onPointerDown={(event) => event.stopPropagation()} onInput={collect} onFocus={() => holdSelection(false)} onKeyDown={handleKey} onDoubleClick={trimWord}
    // Changing to another window is not a click outside: the browser gives the focus back.
    onBlur={(event) => { if (event.relatedTarget?.closest(`[${KEEPS_TEXT}]`)) { holdSelection(true); return; } if (document.hasFocus() || document.activeElement !== ref.current) onBlur(); }}
    onPaste={(event) => { event.preventDefault(); document.execCommand("insertText", false, event.clipboardData.getData("text/plain")); }} />;
}
