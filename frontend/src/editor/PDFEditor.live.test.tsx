// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { PdfEditorObject } from "./types";

type Preview = { page_id: string; scale: number; manifest: { pages: unknown[]; objects: PdfEditorObject[]; document_operations: object } };
const mocks = vi.hoisted(() => {
  const block = (text: string, y: number, id: number, extra = {}) => ({ text, bounds: { x: 20, y, width: 120, height: 14 }, origin: [20, y + 11], font: "Arial", font_xref: 5, size: 11, color: 0, flags: 0, paragraph_id: id, ...extra });
  const inspection = {
    path: "source.pdf", name: "source.pdf", fingerprint: "abc", forms: [], fonts: [], metadata: {}, signatures: [], page_count: 1, image_count: 0, text_block_count: 2, size: 100, table_of_contents: [], has_xfa: false, encrypted: false,
    pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, image_blocks: [{ id: "one", xref: 7, occurrences: 2, bounds: { x: 20, y: 300, width: 40, height: 40 } }, { id: "two", xref: 7, occurrences: 2, bounds: { x: 100, y: 300, width: 40, height: 40 } }], text_blocks: [block("Contrato anual", 40, 1), block("Firma del cliente", 200, 2, { alignment: "center" })] }],
  };
  return { inspection, previews: [] as unknown[], reply: undefined as unknown, startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })) };
});
vi.mock("../bridge", () => ({
  authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]),
  requestBridge: async (command: string, payload: Preview) => {
    if (command !== "preview_pdf_page") return { ok: true, document: mocks.inspection, fonts: [] };
    mocks.previews.push(payload);
    return (mocks.reply as (request: Preview) => unknown)(payload);
  },
  startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(), save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ numPages: 1 }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
vi.mock("./drawings", () => ({ loadDrawings: async () => [], knownDrawings: () => [], releaseDrawings: () => {} }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 60_000 });

const previews = mocks.previews as Preview[];
const picture = ({ page_id, manifest: { objects } }: Preview, warnings = false) => ({
  ok: true, preview: {
    page_id, mime: "image/png", data: "AA==", width: 1, height: 1, objects: objects.map((item) => ({ id: item.id, bounds: item.bounds, font_size: 11 })), warnings: [],
    warning_details: warnings ? objects.map((item) => ({ page: 1, object_id: item.id, code: "letters_substituted", message: "x", font: "Arial", replacement: "Calibri", characters: "Ž" })) : [],
  },
});
let paragraphs: HTMLElement[];
beforeEach(async () => {
  localStorage.clear();
  previews.length = 0;
  mocks.reply = picture;
  mocks.startExport.mockClear();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  paragraphs = await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const shown = () => document.querySelector(".live-picture img");
const editor = () => screen.findByRole("textbox", { name: "Editar párrafo" });
const pause = (time: number) => act(async () => { await new Promise((resolve) => setTimeout(resolve, time)); });
async function write(paragraph: number, text: string) {
  fireEvent.click(paragraphs[paragraph]);
  const field = await editor();
  field.querySelector("span")!.textContent = text;
  fireEvent.input(field);
  return field;
}
async function exported() {
  fireEvent.click(screen.getByRole("button", { name: "Guardar como" }));
  fireEvent.click(screen.getByRole("button", { name: "Exportar PDF" }));
  await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
  return (mocks.startExport.mock.calls[0][3] as { objects: PdfEditorObject[] }).objects;
}

it("asks for nothing when a paragraph is only opened", async () => {
  fireEvent.click(paragraphs[0]);
  await editor();
  await pause(600);
  expect(previews).toEqual([]);
});

it("keeps the paragraph with the caret as text, and shows the real page when it is accepted", async () => {
  const field = await write(0, "Contrato mensual");
  await waitFor(() => expect(shown()).not.toBeNull());
  expect(field.isConnected).toBe(true);
  const sent = previews.map(({ manifest }) => manifest.objects.map((item) => item.payload.text));
  expect(sent).toEqual([["Contrato mensual"], [""]]);
  expect(previews[0].manifest).toMatchObject({ pages: [{ id: "source-0", rotation: 0 }], document_operations: {} });
  fireEvent.keyDown(field, { key: "Enter", ctrlKey: true });
  await pause(200);
  expect(shown()).not.toBeNull();
  expect(document.querySelector(".object-content")).toBeNull();
  // The picture was already here.
  expect(previews).toHaveLength(2);
});

it("goes back to the original page when the change is undone", async () => {
  fireEvent.keyDown(await write(0, "Contrato mensual"), { key: "Enter", ctrlKey: true });
  await waitFor(() => expect(shown()).not.toBeNull());
  fireEvent.click(screen.getByRole("button", { name: "Deshacer" }));
  expect(shown()).toBeNull();
});

it("goes on as before with an engine that has no previews", async () => {
  mocks.reply = () => ({ ok: false, reason: "Comando desconocido: preview_pdf_page" });
  fireEvent.keyDown(await write(0, "Contrato mensual"), { key: "Enter", ctrlKey: true });
  await pause(700);
  expect(previews).toHaveLength(1);
  expect(shown()).toBeNull();
  expect(document.querySelector(".object-content")?.textContent).toBe("Contrato mensual");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("says next to the text what had to be adjusted", async () => {
  mocks.reply = (request: Preview) => picture(request, true);
  await write(0, "Žid");
  const mark = await screen.findByRole("button", { name: /La fuente Arial no tiene estas letras: Ž/ });
  expect(screen.queryByRole("tooltip")).toBeNull();
  fireEvent.click(mark);
  expect(screen.getByRole("tooltip").textContent).toBe("La fuente Arial no tiene estas letras: Ž. Solo ellas usan Calibri.");
});

it("changes one word of a centred paragraph and leaves it centred in its place", async () => {
  await write(1, "Firma del proveedor");
  const [object] = await exported();
  expect(object).toMatchObject({ style: { align: "center" }, bounds: { x: 20 }, payload: { text: "Firma del proveedor", original_align: "center" } });
});

it("exports a new alignment even if the text is the same, and Escape takes it back", async () => {
  fireEvent.click(paragraphs[1]);
  const bar = within(await screen.findByRole("toolbar", { name: "Formato del texto" }));
  expect(bar.getByRole("button", { name: "Alineación: Centro" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(bar.getByRole("button", { name: "Alineación: Izquierda" }));
  fireEvent.keyDown(await editor(), { key: "Escape" });
  expect((screen.getByRole("button", { name: "Deshacer" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(paragraphs[1]);
  fireEvent.click(await screen.findByRole("button", { name: "Alineación: Izquierda" }));
  const objects = await exported();
  expect(objects).toMatchObject([{ style: { align: "left" }, bounds: { x: 20 }, payload: { text: "Firma del cliente", original_align: "center" } }]);
});

it("gives format to the selected letters without losing the selection, and undoes it", async () => {
  fireEvent.click(paragraphs[0]);
  const field = await editor();
  const letters = field.querySelector("span")!.firstChild!;
  act(() => { getSelection()!.setBaseAndExtent(letters, 0, letters, 8); document.dispatchEvent(new Event("selectionchange")); });
  fireEvent.keyDown(field, { key: "b", ctrlKey: true });
  const pieces = () => [...field.querySelectorAll("span")].map((span) => [span.textContent, span.style.fontWeight === "bold"]);
  expect(pieces()).toEqual([["Contrato", true], [" anual", false]]);
  expect(getSelection()!.toString()).toBe("Contrato");
  expect(screen.getByRole("button", { name: "Negrita" }).getAttribute("aria-pressed")).toBe("true");
  const size = screen.getByRole("combobox", { name: /Tamaño/ }) as HTMLInputElement;
  act(() => size.focus());
  fireEvent.change(size, { target: { value: "16,5" } });
  fireEvent.keyDown(size, { key: "Enter" });
  expect(document.activeElement).toBe(field);
  expect(size.value).toBe("16.5");
  fireEvent.keyDown(field, { key: "z", ctrlKey: true });
  expect(size.value).toBe("11");
  fireEvent.keyDown(field, { key: "z", ctrlKey: true });
  expect(pieces()).toEqual([["Contrato anual", false]]);
  fireEvent.keyDown(field, { key: "y", ctrlKey: true });
  const [object] = await exported();
  expect(object.payload.runs).toMatchObject([{ text: "Contrato", flags: 16, font: "Arial-Bold", font_xref: null, size: 11 }, { text: " anual", flags: 0, font_xref: 5 }]);
});

it("reaches the format with the keyboard and comes back to the text", async () => {
  fireEvent.click(paragraphs[0]);
  const field = await editor();
  fireEvent.keyDown(field, { key: "F10", altKey: true });
  const font = screen.getByRole("combobox", { name: /Fuente/ });
  expect(document.activeElement).toBe(font);
  expect(field.isConnected).toBe(true);
  fireEvent.keyDown(font, { key: "Escape" });
  expect(document.activeElement).toBe(field);
});

it("lists the changes before exporting, goes to each one and takes back only that", async () => {
  fireEvent.keyDown(await write(0, "Contrato mensual"), { key: "Enter", ctrlKey: true });
  fireEvent.keyDown(await write(1, "Firma del proveedor"), { key: "Enter", ctrlKey: true });
  fireEvent.click(screen.getByRole("button", { name: "Guardar como" }));
  const dialog = within(screen.getByRole("dialog"));
  const items = within(dialog.getByRole("region", { name: "Cambios" })).getAllByRole("listitem");
  expect(items.map((item) => [item.querySelector("del")!.textContent, item.querySelector("ins")!.textContent])).toEqual([["anual", "mensual"], ["cliente", "proveedor"]]);
  fireEvent.click(within(items[0]).getByRole("button", { name: /Ir a este cambio/ }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.querySelectorAll(".object-edit_text.selected")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Cambios" }));
  fireEvent.click(screen.getAllByRole("button", { name: /Deshacer este cambio/ })[0]);
  expect(screen.getAllByRole("button", { name: /Deshacer este cambio/ })).toHaveLength(1);
  expect((await exported()).map((item) => item.payload.text)).toEqual(["Firma del proveedor"]);
});

it("draws the change of an image, and of its copies, until the real page arrives", async () => {
  let arrive = () => {};
  mocks.reply = (request: Preview) => new Promise((resolve) => { arrive = () => resolve(picture(request)); });
  fireEvent.click(screen.getAllByRole("button", { name: "Seleccionar imagen del PDF" })[0]);
  fireEvent.click(await screen.findByRole("button", { name: "Cambiar todas" }));
  fireEvent.click(screen.getByRole("button", { name: "Voltear en horizontal" }));
  expect(document.querySelectorAll(".image-repeated-preview")).toHaveLength(1);
  await waitFor(() => expect(previews.length).toBeGreaterThan(0));
  expect(previews[0].manifest.objects).toMatchObject([{ payload: { image_id: "one", flip_x: true, scope: "all" } }]);
  await act(async () => arrive());
  await waitFor(() => expect(shown()).not.toBeNull());
  expect(document.querySelectorAll(".image-repeated-preview, .object-content, .edit-text-mask")).toHaveLength(0);
});
