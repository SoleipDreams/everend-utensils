// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const block = (text: string, y: number) => ({ text, bounds: { x: 30, y, width: 100, height: 11 }, origin: [30, y + 10], font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: y });
  const document = {
    path: "source.pdf", name: "source.pdf", fingerprint: "abc", forms: [], signatures: [], fonts: [], metadata: {}, page_count: 1, image_count: 0, text_block_count: 1, size: 100, table_of_contents: [],
    pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: [block("texto original", 40)], image_blocks: [], annotations: [] }],
  };
  return { document };
});
vi.mock("../bridge", () => ({ authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: async () => ({ ok: true, document: mocks.document }), startEditorExport: vi.fn(), cancelOperation: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {}, onDragDropEvent: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(), save: vi.fn() }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ loadingTask: { destroy: vi.fn() }, getPage: async () => { throw new Error("not rendered in tests"); } }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";
import { DRAFT_PREFIX } from "./drafts";

vi.setConfig({ testTimeout: 30_000 });
const paragraph = () => screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
const editor = () => screen.getByRole<HTMLElement>("textbox", { name: "Editar párrafo" });
const button = (name: string | RegExp) => screen.queryByRole("button", { name });
const stored = () => Object.keys(localStorage).filter((key) => key.startsWith(DRAFT_PREFIX)).map((key) => localStorage.getItem(key)!);
const show = async () => { const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />); await screen.findByText("Guardar como"); return view; };
const change = async (text: string) => {
  fireEvent.click((await paragraph())[0]);
  editor().querySelector("span")!.textContent = text;
  fireEvent.input(editor());
  fireEvent.keyDown(editor(), { key: "Enter", ctrlKey: true });
};
const save = () => fireEvent.click(button("Guardar progreso")!);

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  vi.spyOn(document, "hasFocus").mockReturnValue(true);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("says nothing about a PDF without saved changes, or whose saved copy has none", async () => {
  await show();
  expect(button("Empezar desde el original")).toBeNull();
  fireEvent.keyDown(window, { key: "s", ctrlKey: true });
  cleanup();
  await show();
  expect(button("Empezar desde el original")).toBeNull();
});

it("warns when changes come back, and goes to the original and back without losing them", async () => {
  await show();
  await change("texto cambiado");
  save();
  const before = stored();
  expect(before).toHaveLength(1);
  cleanup();

  const { container } = await show();
  expect(container.textContent).toMatch(/Recuperamos tus cambios del \d+ de \S+/);
  expect(container.textContent).toContain("texto cambiado");
  fireEvent.click(button("Empezar desde el original")!);
  expect(container.textContent).not.toContain("texto cambiado");
  expect(container.textContent).toContain("Estás viendo el original");
  expect(container.textContent).not.toContain("source.pdf *");
  expect(stored()).toEqual(before);
  fireEvent.click(button("Volver a mis cambios")!);
  expect(container.textContent).toContain("texto cambiado");
  fireEvent.click(button("Continuar")!);
  expect(button("Empezar desde el original")).toBeNull();
  expect(container.textContent).toContain("texto cambiado");
});

it("steps aside once the user edits, so that new work cannot be replaced by accident", async () => {
  await show();
  await change("texto cambiado");
  save();
  cleanup();
  await show();
  fireEvent.click(button("Empezar desde el original")!);
  await change("otro cambio");
  expect(button("Volver a mis cambios")).toBeNull();
  expect(stored()[0]).toContain("texto cambiado");
  save();
  expect(stored()[0]).toContain("otro cambio");
});
