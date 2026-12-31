// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
vi.mock("../bridge", () => ({ requestBridge: vi.fn(async () => ({ ok: true, fonts: [{ xref: 12, data: btoa("font") }, { xref: 13, data: btoa("bold-font") }] })) }));
import { requestBridge } from "../bridge";
import { RichTextEditor, RichTextPreview, watchFontFailures } from "./RichTextEditor";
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

describe("leaving the text", () => {
  function open() {
    const [exit, change, blur] = [vi.fn(), vi.fn(), vi.fn()];
    const view = render(<RichTextEditor object={object} zoom={1} label="Keys" onChange={change} onBlur={blur} onExit={exit} />);
    return { exit, change, blur, view, editor: view.getByRole("textbox", { name: "Keys" }) };
  }

  it("tells how the user leaves with the keyboard and lets Enter break the line", () => {
    const { exit, editor, view } = open();
    for (const key of [{ key: "Escape" }, { key: "Enter", ctrlKey: true }, { key: "Tab" }, { key: "Tab", shiftKey: true }]) expect(fireEvent.keyDown(editor, key)).toBe(false);
    expect(exit.mock.calls.flat()).toEqual(["cancel", "accept", "next", "previous"]);
    expect(fireEvent.keyDown(editor, { key: "Enter" })).toBe(true);
    fireEvent.keyDown(editor, { key: "Escape", isComposing: true });
    expect(exit).toHaveBeenCalledTimes(4);
    view.unmount();
  });

  it("reads line breaks without adding one at the end", () => {
    const { change, editor, view } = open();
    const typed = (html: string) => { editor.innerHTML = html; fireEvent.input(editor); return change.mock.calls[change.mock.calls.length - 1][0]; };
    expect(typed("<span data-run='0'>a</span><div><br></div><div><span data-run='0'>b</span></div>")).toBe("a\n\nb");
    expect(typed("<span data-run='0'>a</span><div><span data-run='0'><br></span></div>")).toBe("a\n");
    expect(typed("<br>")).toBe("");
    view.unmount();
  });

  it("stays open when the window loses the focus", () => {
    const { blur, editor, view } = open();
    const focus = vi.spyOn(document, "hasFocus").mockReturnValue(false);
    fireEvent.blur(editor);
    expect(blur).not.toHaveBeenCalled();
    focus.mockReturnValue(true);
    fireEvent.blur(editor);
    expect(blur).toHaveBeenCalledTimes(1);
    focus.mockRestore();
    view.unmount();
  });
});

describe("fonts that cannot be loaded", () => {
  it("names each one once, but not those with an equivalent font", async () => {
    const previous = Object.getOwnPropertyDescriptor(document, "fonts");
    Object.defineProperty(document, "fonts", { configurable: true, value: { add: vi.fn() } });
    vi.stubGlobal("FontFace", class { load = async () => { throw new Error("broken"); }; });
    vi.mocked(requestBridge).mockImplementation(async () => ({ ok: true, fonts: [{ xref: 21, data: btoa("broken") }] }) as never);
    const listener = vi.fn();
    const stop = watchFontFailures(listener);
    const run = { size: 10, color: 0, flags: 0 };
    const runs = [{ ...run, text: "a", font: "ABCDEF+Garamond", font_xref: 21 }, { ...run, text: "b", font: "Futura", font_xref: 22 }, { ...run, text: "c", font: "Helvetica", font_xref: 23 }];
    const source = { path: "source.pdf", pageIndex: 0, password: "", cacheKey: "broken-fonts" };
    const view = render(<RichTextPreview runs={runs} zoom={1} fontSource={source} />);
    await waitFor(() => expect(listener).toHaveBeenCalledTimes(1));
    expect([...listener.mock.calls[0][0]].sort()).toEqual(["Futura", "Garamond"]);
    view.unmount();
    const calls = vi.mocked(requestBridge).mock.calls.length;
    const again = render(<RichTextPreview runs={runs} zoom={1} fontSource={source} />);
    await waitFor(() => expect(vi.mocked(requestBridge).mock.calls.length).toBeGreaterThan(calls));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(listener).toHaveBeenCalledTimes(1);
    again.unmount();
    stop();
    vi.unstubAllGlobals();
    if (previous) Object.defineProperty(document, "fonts", previous); else Reflect.deleteProperty(document, "fonts");
  });
});
