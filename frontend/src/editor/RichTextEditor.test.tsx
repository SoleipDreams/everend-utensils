// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
vi.mock("../bridge", () => ({ requestBridge: vi.fn(async () => ({ ok: true, fonts: [{ xref: 12, data: btoa("font") }, { xref: 13, data: btoa("bold-font") }] })) }));
import { requestBridge } from "../bridge";
import { RichTextEditor, RichTextPreview } from "./RichTextEditor";
import { refreshDraftInspection } from "./drafts";
import type { PdfEditorDocument, PdfEditorObject } from "./types";

const object: PdfEditorObject = {
  id: "p", page_id: "p1", type: "edit_text", bounds: { x: 0, y: 0, width: 200, height: 40 }, rotation: 0, z_index: 1, style: {},
  payload: { text: "Normal Bold", runs: [
    { text: "Normal ", font: "ArialMT", font_xref: 12, size: 10, color: 0, flags: 0 },
    { text: "Bold", font: "Arial-BoldMT", font_xref: 13, size: 10, color: 0, flags: 16 },
  ] },
};

describe("paragraph editing", () => {
  it("loads embedded fonts for the local editing preview", async () => {
    const add = vi.fn();
    const previous = Object.getOwnPropertyDescriptor(document, "fonts");
    Object.defineProperty(document, "fonts", { configurable: true, value: { add } });
    const load = vi.fn().mockResolvedValue({});
    const descriptors: Array<{ weight?: string; style?: string }> = [];
    vi.stubGlobal("FontFace", class {
      constructor(_family: string, _bytes: ArrayBuffer, descriptor: { weight?: string; style?: string }) { descriptors.push(descriptor); }
      load = load;
    });
    const fontSource = { path: "source.pdf", pageIndex: 0, password: "", cacheKey: "fixture-embedded-font" };
    const view = render(<RichTextEditor object={object} zoom={1} label="Font preview" fontSource={fontSource} onChange={() => {}} onBlur={() => {}} />);
    await waitFor(() => expect(add).toHaveBeenCalledTimes(2));
    expect(descriptors).toEqual([{ weight: "400", style: "normal" }, { weight: "700", style: "normal" }]);
    expect(requestBridge).toHaveBeenCalledWith("extract_pdf_fonts", expect.objectContaining({ input_file: "source.pdf", page_index: 0, xrefs: [12, 13] }));
    expect(view.getByRole("textbox").querySelector("span")?.style.fontFamily).toContain("everend-");
    view.unmount();
    vi.unstubAllGlobals();
    if (previous) Object.defineProperty(document, "fonts", previous); else Reflect.deleteProperty(document, "fonts");
  });

  it("keeps the styles and font references when text is changed and zoom changes", () => {
    const change = vi.fn();
    const view = render(<RichTextEditor object={object} zoom={1} label="Edit" onChange={change} onBlur={() => {}} />);
    const editor = screen.getByRole("textbox");
    const spans = editor.querySelectorAll("span");
    expect(spans[1].style.fontWeight).toBe("bold");
    spans[1].textContent = "Bolder";
    fireEvent.input(editor);
    expect(change).toHaveBeenLastCalledWith("Normal Bolder", expect.arrayContaining([
      expect.objectContaining({ text: "Normal ", font_xref: 12, flags: 0 }),
      expect.objectContaining({ text: "Bolder", font_xref: 13, flags: 16 }),
    ]));
    view.rerender(<RichTextEditor object={object} zoom={2} label="Edit" onChange={change} onBlur={() => {}} />);
    expect(spans[1].style.fontSize).toBe("20px");
    expect(spans[1].textContent).toBe("Bolder");
    view.unmount();
  });

  it("inherits the neighboring style for text inserted at a run boundary", () => {
    const change = vi.fn();
    const view = render(<RichTextEditor object={object} zoom={1} label="Boundary" onChange={change} onBlur={() => {}} />);
    const editor = screen.getByRole("textbox", { name: "Boundary" });
    editor.appendChild(document.createTextNode("!"));
    fireEvent.input(editor);
    const runs = change.mock.calls[change.mock.calls.length - 1]?.[1];
    expect(runs[runs.length - 1]).toEqual(expect.objectContaining({ text: "!", flags: 16, font_xref: 13 }));
    view.unmount();
  });

  it("keeps mixed formatting visible after editing closes", () => {
    const runs = object.payload.runs as Array<{ text: string; font: string; flags: number; size: number }>;
    const view = render(<RichTextPreview runs={runs} zoom={1} />);
    expect(view.getByText("Bold").style.fontWeight).toBe("bold");
    expect(view.getByText("Normal").style.fontWeight).toBe("normal");
    view.unmount();
  });

  it("refreshes source detection while preserving reordered pages and edits", () => {
    const page = { id: "p1", kind: "source" as const, source_index: 0, source_path: "source.pdf", width: 100, height: 100, rotation: 0 };
    const saved: PdfEditorDocument = { pages: [{ ...page, text_blocks: [{ text: "old", bounds: { x: 1, y: 1, width: 5, height: 5 }, font: "Arial", size: 10, color: 0 }] }], objects: [object], document_operations: {} };
    const fresh: PdfEditorDocument = { ...saved, pages: [{ ...page, text_blocks: [{ text: "fresh", bounds: { x: 1, y: 1, width: 5, height: 5 }, font: "Arial", size: 10, color: 0, paragraph_id: 7 }] }] };
    const result = refreshDraftInspection(saved, fresh, "source.pdf");
    expect(result.pages[0].text_blocks?.[0].paragraph_id).toBe(7);
    expect(result.objects).toEqual([object]);
  });
});
