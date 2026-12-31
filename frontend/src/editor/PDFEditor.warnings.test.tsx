// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const block = (text: string, y: number, id: number, extra = {}) => ({ text, bounds: { x: 20, y, width: 120, height: 14 }, origin: [20, y + 11], font: "Arial", font_xref: 5, size: 11, color: 0, flags: 0, paragraph_id: id, ...extra });
  const inspection = {
    path: "source.pdf", name: "source.pdf", fingerprint: "abc", forms: [], fonts: [], metadata: {}, signatures: [], page_count: 1, image_count: 0, text_block_count: 2, size: 100, table_of_contents: [], has_xfa: false, encrypted: false,
    pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, image_blocks: [], text_blocks: [block("Contrato anual", 40, 1), block("Contrato inclinado", 200, 2, { locked_reason: "el texto está inclinado" })] }],
  };
  return { inspection, startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })), listeners: [] as Array<(event: { payload: unknown }) => void> };
});
vi.mock("../bridge", () => ({
  authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: async () => ({ ok: true, document: mocks.inspection }),
  startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: { payload: unknown }) => void) => { mocks.listeners.push(handler); return () => {}; } }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(), save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ numPages: 1 }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
vi.mock("./drawings", () => ({ loadDrawings: async () => [], knownDrawings: () => [], releaseDrawings: () => {} }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 60_000 });

let paragraphs: HTMLElement[];
beforeEach(async () => {
  localStorage.clear();
  mocks.listeners.length = 0;
  mocks.startExport.mockClear();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  paragraphs = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

async function exported() {
  fireEvent.click(screen.getByRole("button", { name: "Guardar como" }));
  fireEvent.click(screen.getByRole("button", { name: "Exportar PDF" }));
  await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
  return (mocks.startExport.mock.calls[0][3] as { objects: Array<{ id: string; payload: { text: string } }> }).objects;
}

it("does not export a paragraph that was only selected", async () => {
  fireEvent.click(paragraphs[0]);
  await screen.findByRole("textbox", { name: "Editar párrafo" });
  expect(await exported()).toEqual([]);
});

it("explains why slanted text cannot be changed instead of opening it", () => {
  fireEvent.click(paragraphs[1]);
  expect(screen.queryByRole("textbox", { name: "Editar párrafo" })).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("Este texto todavía no se puede cambiar");
});

it("replaces everything except the text that is locked, and shows what was adjusted", async () => {
  fireEvent.keyDown(document.body, { key: "f", ctrlKey: true });
  fireEvent.change(screen.getByRole("textbox", { name: /Buscar/ }), { target: { value: "Contrato" } });
  fireEvent.change(screen.getByRole("textbox", { name: /Reemplazar/ }), { target: { value: "Žid" } });
  fireEvent.click(screen.getByRole("button", { name: /Reemplazar (todo|1)/ }));
  const objects = await exported();
  expect(objects.map((item) => item.payload.text)).toEqual(["Žid anual"]);
  const warning = { page: 1, object_id: objects[0].id, code: "letters_substituted", message: "x", font: "Arial", replacement: "Calibri", characters: "Ž" };
  act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "result", ok: true, output_files: ["output.pdf"], warning_details: [warning, warning, { ...warning, page: null, code: "signatures_removed", message: "y" }] } })));
  const panel = within(screen.getByRole("region", { name: "Ajustes en el PDF exportado" }));
  expect(panel.getAllByRole("listitem")).toHaveLength(1);
  panel.getByText("La fuente Arial no tiene estas letras: Ž. Solo ellas usan Calibri.");
  fireEvent.click(panel.getByRole("button", { name: "Página 1" }));
  expect(document.querySelector(".object-edit_text.selected")).not.toBeNull();
});
