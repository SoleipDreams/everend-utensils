import { useEffect, useRef, type CSSProperties, type KeyboardEvent } from "react";
import type { PdfEditorObject } from "./types";
import { requestBridge } from "../bridge";

type TextRun = { text: string; font?: string; font_xref?: number | null; size?: number; color?: number; flags?: number };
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
  return <span style={{ display: "block", width: "100%", lineHeight: 1.1, overflowWrap: "break-word", textAlign: align || "left", fontSize: runs.length ? `${(runs[0].size || 11) * zoom}px` : undefined, ...placement }}>{runs.map((run, index) => <span key={index} style={{ ...runStyle(run, zoom, fontSource), lineHeight: "inherit" }}>{run.text}</span>)}</span>;
}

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
  useEffect(() => {
    const editor = ref.current;
    if (!editor) return;
    editor.replaceChildren();
    initialRuns.current.forEach((run, index) => {
      const span = document.createElement("span");
      span.dataset.run = String(index);
      span.textContent = run.text;
      Object.assign(span.style, runStyle(run, zoom, fontSource));
      editor.appendChild(span);
    });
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
  }, []); // A new editing session mounts a new component.

  useEffect(() => {
    ref.current?.querySelectorAll<HTMLElement>("[data-run]").forEach((span) => {
      const run = initialRuns.current[Number(span.dataset.run)];
      if (run) Object.assign(span.style, runStyle(run, zoom, fontSource));
    });
  }, [zoom, fontSource?.cacheKey]);

  useEmbeddedFonts(initialRuns.current, fontSource);

  function collect() {
    const runs: TextRun[] = [];
    const fallback = initialRuns.current[0] || { text: "" };
    const adjacentStyle = (node: Node, inherited: TextRun): TextRun => {
      for (const direction of ["previousSibling", "nextSibling"] as const) {
        let sibling = node[direction];
        while (sibling) {
          if (sibling instanceof HTMLElement) {
            const candidates = [sibling, ...Array.from(sibling.querySelectorAll<HTMLElement>("[data-run]"))].filter((element) => element.dataset.run !== undefined);
            const nearest = direction === "previousSibling" ? candidates[candidates.length - 1] : candidates[0];
            if (nearest) return initialRuns.current[Number(nearest.dataset.run)] || inherited;
          }
          sibling = sibling[direction];
        }
      }
      return inherited;
    };
    const visit = (node: Node, inherited: TextRun) => {
      if (node.nodeType === Node.TEXT_NODE) {
        const style = node.parentNode === ref.current ? adjacentStyle(node, inherited) : inherited;
        if (node.textContent) runs.push({ ...style, text: node.textContent });
        return;
      }
      if (!(node instanceof HTMLElement)) return;
      const index = node.dataset.run;
      const style = index !== undefined ? (initialRuns.current[Number(index)] || inherited) : node.parentNode === ref.current ? adjacentStyle(node, inherited) : inherited;
      if (node.tagName === "BR") { runs.push({ ...style, text: "\n" }); return; }
      if (node !== ref.current && /^(DIV|P)$/.test(node.tagName) && runs.length && !runs[runs.length - 1].text.endsWith("\n")) runs.push({ ...style, text: "\n" });
      node.childNodes.forEach((child) => visit(child, style));
    };
    if (ref.current) visit(ref.current, fallback);
    // The last break only gives height to an empty line, and the text has no such break.
    let last: Node | null | undefined = ref.current;
    while (last?.lastChild) last = last.lastChild;
    if (last?.nodeName === "BR") runs.pop();
    onChange(runs.map((run) => run.text).join(""), runs);
  }

  function handleKey(event: KeyboardEvent<HTMLDivElement>) {
    // While composing, for example in Japanese, these keys belong to the input method.
    if (event.nativeEvent.isComposing) return;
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

  return <div ref={ref} className="inline-rich-editor" style={{ background, textAlign: object.style.align || "left", fontSize: `${(initialRuns.current[0]?.size || 11) * zoom}px`, ...placement }} contentEditable suppressContentEditableWarning role="textbox" aria-multiline="true" aria-label={label}
    onPointerDown={(event) => event.stopPropagation()} onInput={collect} onKeyDown={handleKey} onDoubleClick={trimWord}
    // Changing to another window is not a click outside: the browser gives the focus back.
    onBlur={() => { if (document.hasFocus() || document.activeElement !== ref.current) onBlur(); }}
    onPaste={(event) => { event.preventDefault(); document.execCommand("insertText", false, event.clipboardData.getData("text/plain")); }} />;
}
