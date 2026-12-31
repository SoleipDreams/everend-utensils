// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const blocks = [
    { text: "Normal ", bounds: { x: 30, y: 40, width: 45, height: 11 }, origin: [30, 50], font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: 4 },
    { text: "bold ", bounds: { x: 75, y: 38.5, width: 25, height: 11 }, origin: [75, 50], font: "Arial-BoldMT", font_xref: 11, size: 10, color: 0, flags: 16, paragraph_id: 4 },
    { text: "continuation", bounds: { x: 30, y: 52, width: 60, height: 11 }, origin: [30, 62], font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: 4 },
    { text: "Next paragraph", bounds: { x: 30, y: 80, width: 70, height: 11 }, font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: 5 },
  ];
  const inspection = { path: "source.pdf", name: "source.pdf", fingerprint: "abc", pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: blocks, image_blocks: [] }], forms: [], signatures: [], fonts: [], images: [], metadata: {}, page_count: 1, image_count: 0, text_block_count: blocks.length, size: 100, table_of_contents: [], has_xfa: false, encrypted: false };
  return { inspection, startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })) };
});
vi.mock("../bridge", () => ({ authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: async () => ({ ok: true, document: mocks.inspection }), startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(), save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ numPages: 1 }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 60_000 });

beforeEach(() => { localStorage.clear(); mocks.startExport.mockClear(); vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("PDF paragraph flow", () => {
  it("uses one hover and click region for all lines and preserves styles after editing and reopening", async () => {
    const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    const buttons = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
    expect(buttons).toHaveLength(2);
    fireEvent.pointerOver(buttons[0]);
    const highlight = view.container.querySelector<HTMLElement>(".content-hover-highlight.visible");
    expect(highlight?.style.height).toBe(`${24.5 * 0.95}px`);
    fireEvent.click(buttons[0], { clientX: 35, clientY: 45 });
    const editor = await screen.findByRole("textbox", { name: "Editar párrafo" });
    expect(editor.textContent).toBe("Normal bold continuation");
    const runs = editor.querySelectorAll("span");
    expect(runs[1].style.fontWeight).toBe("bold");
    runs[1].textContent = "BOLDER";
    fireEvent.input(editor);
    fireEvent.blur(editor);
    const edited = view.container.querySelector<HTMLElement>(".object-edit_text")!;
    expect(edited.textContent).toContain("BOLDER");
    expect(within(edited).getByText("BOLDER").style.fontWeight).toBe("bold");
    fireEvent.pointerDown(edited, { clientX: 40, clientY: 45 });
    expect((await screen.findByRole("textbox", { name: "Editar párrafo" })).textContent).toContain("BOLDER");
  });

  it("leaves undo inside the paragraph editor to the browser", async () => {
    render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" }))[0]);
    const editor = await screen.findByRole("textbox", { name: "Editar párrafo" });
    const undo = new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true, cancelable: true });
    editor.dispatchEvent(undo);
    expect(undo.defaultPrevented).toBe(false);
  });

  it("supports selecting and replacing text across normal and bold fragments", async () => {
    const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    const buttons = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
    fireEvent.click(buttons[0]);
    const editor = await screen.findByRole("textbox", { name: "Editar párrafo" });
    const spans = editor.querySelectorAll("span");
    const range = document.createRange();
    range.setStart(spans[0].firstChild!, 3);
    range.setEnd(spans[1].firstChild!, 2);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    expect(selection.toString()).toBe("mal bo");
    range.deleteContents();
    range.insertNode(document.createTextNode("XY"));
    fireEvent.input(editor);
    fireEvent.blur(editor);
    const edited = view.container.querySelector<HTMLElement>(".object-edit_text")!;
    expect(edited.textContent).toBe("NorXYld continuation");
    expect(within(edited).getByText("XY").style.fontWeight).toBe("normal");
    expect(within(edited).getByText("ld").style.fontWeight).toBe("bold");
  });

  it("saves and restores an edited paragraph with its font runs", async () => {
    const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" }))[0]);
    const editor = await screen.findByRole("textbox", { name: "Editar párrafo" });
    editor.querySelectorAll("span")[1].textContent = "SavedBold";
    fireEvent.input(editor);
    fireEvent.blur(editor);
    fireEvent.click(screen.getByRole("button", { name: "Guardar progreso" }));
    view.unmount();
    const reopened = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
    const edited = reopened.container.querySelector<HTMLElement>(".object-edit_text")!;
    expect(edited.textContent).toContain("SavedBold");
    expect(within(edited).getByText("SavedBold").style.fontWeight).toBe("bold");
    fireEvent.pointerDown(edited);
    expect((await screen.findByRole("textbox", { name: "Editar párrafo" })).textContent).toContain("SavedBold");
  });

  it("keeps the paragraph region aligned when zooming and undoes an edit", async () => {
    const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    const buttons = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
    const workspace = view.container.querySelector<HTMLElement>(".pdf-page-workspace")!;
    fireEvent.wheel(workspace, { ctrlKey: true, deltaY: -100 });
    await waitFor(() => expect(parseFloat(buttons[0].style.height)).toBeCloseTo(24.5 * 0.95 * 1.1));
    fireEvent.click(buttons[0]);
    const editor = await screen.findByRole("textbox", { name: "Editar párrafo" });
    editor.querySelectorAll("span")[1].textContent = "Modified";
    fireEvent.input(editor);
    fireEvent.blur(editor);
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    // Undoing the only change also takes the paragraph out of the document.
    expect(view.container.querySelector(".object-edit_text")).toBeNull();
    fireEvent.click(buttons[0]);
    const reopened = await screen.findByRole("textbox", { name: "Editar párrafo" });
    expect(reopened.textContent).toBe("Normal bold continuation");
  });

  it("refreshes old draft regions and keeps the saved paragraph object", async () => {
    const oldPage = { ...mocks.inspection.pages[0], kind: "source", source_path: "source.pdf", text_blocks: [{ ...mocks.inspection.pages[0].text_blocks[0], paragraph_id: 99 }] };
    const object = { id: "saved", page_id: "source-0", type: "edit_text", bounds: { x: 10, y: 180, width: 100, height: 20 }, rotation: 0, z_index: 1, style: { font_size: 10 }, payload: { text: "Saved edit", original_text: "Original" } };
    localStorage.setItem("everend-pdf-editor-draft:source.pdf:abc", JSON.stringify({ document: { pages: [oldPage], objects: [object], document_operations: {} } }));
    const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    const buttons = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
    expect(buttons).toHaveLength(2);
    expect(view.container.querySelector(".object-edit_text")?.textContent).toBe("Saved edit");
    fireEvent.pointerDown(view.container.querySelector<HTMLElement>(".object-edit_text")!);
    expect((await screen.findByRole("textbox", { name: "Editar párrafo" })).textContent).toBe("Saved edit");
  });

  it("exports the edited runs and allows substitute letters by default", async () => {
    const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    const buttons = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
    fireEvent.click(buttons[0]);
    const editor = await screen.findByRole("textbox", { name: "Editar párrafo" });
    editor.querySelectorAll("span")[1].textContent = "Changed";
    fireEvent.input(editor);
    fireEvent.blur(editor);
    fireEvent.click(screen.getByRole("button", { name: "Guardar como" }));
    expect((await screen.findByRole<HTMLInputElement>("checkbox", { name: /Permitir fuente alternativa/ })).checked).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Exportar PDF" }));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    const manifest = mocks.startExport.mock.calls[0][3] as { objects: Array<{ payload: { text: string; runs: Array<{ text: string; flags: number }> } }>; export_options: { allow_font_fallback: boolean } };
    expect(manifest.export_options.allow_font_fallback).toBe(true);
    expect(manifest.objects[0].payload.text).toContain("Changed");
    expect(manifest.objects[0].payload.runs).toEqual(expect.arrayContaining([expect.objectContaining({ text: "Changed", flags: 16 })]));
    view.unmount();
  });
});
