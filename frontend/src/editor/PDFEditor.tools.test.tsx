// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const block = (text: string, y: number) => ({ text, bounds: { x: 30, y, width: 100, height: 11 }, origin: [30, y + 10], font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: y });
  const page = (index: number) => ({ id: `source-${index}`, source_index: index, width: 300, height: 400, rotation: 0, text_blocks: [block(`Factura ${index}`, 40)], image_blocks: index ? [] : [{ id: "image-1", bounds: { x: 50, y: 200, width: 80, height: 60 } }] });
  const inspection = (path: string) => ({ path, name: path, fingerprint: "abc", pages: [page(0), page(1)], forms: [], signatures: [], fonts: [], metadata: {}, page_count: 2, image_count: 1, text_block_count: 2, size: 100, table_of_contents: [], has_xfa: false, encrypted: false });
  return {
    openDialog: vi.fn(), openFile: vi.fn(async () => {}), openPath: vi.fn(async () => {}), startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })),
    listeners: [] as Array<(event: { payload: unknown }) => void>,
    request: vi.fn(async (command: string, payload: { input_file: string }) => command === "preview_image" ? { ok: true, preview: { data_uri: "data:image/png;base64,AA", width: 200, height: 100 } } : { ok: true, document: inspection(payload.input_file) }),
  };
});
vi.mock("../bridge", () => ({ authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: mocks.request, startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: mocks.openPath, openFile: mocks.openFile }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: { payload: unknown }) => void) => { mocks.listeners.push(handler); return () => {}; } }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: mocks.openDialog, save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ loadingTask: { destroy: vi.fn() }, getPage: async () => { throw new Error("not rendered in tests"); } }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 30_000 });
let view: ReturnType<typeof render>;
const overlay = () => view.container.querySelector<HTMLElement>(".editor-overlay")!;
const tool = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
/** jsdom reports an empty page box, so page point = page centre + client offset / zoom. */
function pointer(type: "pointerDown" | "pointerMove" | "pointerUp", x: number, y: number) {
  fireEvent[type](overlay(), { button: 0, clientX: (x - 150) * 0.95, clientY: (y - 200) * 0.95 });
}
function drag(from: [number, number], to: [number, number]) { pointer("pointerDown", ...from); pointer("pointerMove", ...to); pointer("pointerUp", ...to); }
async function exportedManifest() {
  fireEvent.click(screen.getByRole("button", { name: "Guardar como" }));
  fireEvent.click(await screen.findByRole("button", { name: "Exportar PDF" }));
  await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
  return mocks.startExport.mock.calls[0][3] as { pages: Array<Record<string, any>>; objects: Array<Record<string, any>>; document_operations: Record<string, any> };
}

beforeEach(async () => {
  // jsdom has no PointerEvent, and without it the coordinates of the events are lost.
  if (!window.PointerEvent) window.PointerEvent = class extends MouseEvent {} as unknown as typeof PointerEvent;
  localStorage.clear();
  mocks.listeners.length = 0;
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("PDF editor tools", () => {
  it("draws objects with the dragged size, tight ink and direction-aware lines", async () => {
    tool("Texto"); drag([20, 100], [140, 150]);
    tool("Lápiz"); drag([40, 60], [90, 100]);
    expect(view.container.querySelector(".object-ink polyline")).not.toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "Forma" }), { target: { value: "arrow" } });
    drag([200, 300], [150, 250]);
    const { objects } = await exportedManifest();
    expect(objects.map((item) => item.type)).toEqual(["text", "ink", "shape"]);
    expect(objects[0].bounds.width).toBeCloseTo(120);
    expect(objects[1].bounds.height).toBeCloseTo(40);
    expect(objects[1].payload.original_bounds).toEqual(objects[1].bounds);
    expect(objects[2].payload).toMatchObject({ shape: "arrow", flip_x: true, flip_y: true });
  });

  it("marks a paragraph with one click and only its lines", async () => {
    tool("Resaltar"); pointer("pointerDown", 60, 45); pointer("pointerUp", 60, 45);
    const { objects } = await exportedManifest();
    expect(objects[0]).toMatchObject({ type: "highlight", bounds: { x: 30, y: 40, width: 100, height: 11 } });
    expect(objects[0].payload.rects).toHaveLength(1);
  });

  it("replaces and deletes an image of the document", async () => {
    fireEvent.click(screen.getByRole("button", { name: "Seleccionar imagen del PDF" }));
    mocks.openDialog.mockResolvedValueOnce("logo.png");
    fireEvent.click(screen.getByRole("button", { name: "Reemplazar imagen" }));
    await waitFor(() => expect(view.container.querySelector(".object-edit_image img")).not.toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Eliminar imagen" }));
    const { objects } = await exportedManifest();
    expect(objects).toHaveLength(1);
    expect(objects[0]).toMatchObject({ type: "edit_image", payload: { action: "delete", original_bounds: { x: 50, y: 200, width: 80, height: 60 } } });
  });

  it("finds in all pages and replaces everything at once", async () => {
    fireEvent.keyDown(document.body, { key: "f", ctrlKey: true });
    fireEvent.change(screen.getByRole("textbox", { name: "Buscar en el documento" }), { target: { value: "factura" } });
    expect(await screen.findByText("1 / 2")).toBeTruthy();
    expect(view.container.querySelectorAll(".find-match.current")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Siguiente" }));
    expect(screen.getByRole<HTMLInputElement>("textbox", { name: "Ir a la página" }).value).toBe("2");
    fireEvent.change(screen.getByRole("textbox", { name: "Reemplazar con" }), { target: { value: "Recibo" } });
    fireEvent.click(screen.getByRole("button", { name: "Reemplazar todo" }));
    expect(await screen.findByText("Sin resultados")).toBeTruthy();
    const { objects } = await exportedManifest();
    expect(objects.map((item) => item.payload.text)).toEqual(["Recibo 0", "Recibo 1"]);
  });

  it("exports the document panel and the crop, and previews them", async () => {
    fireEvent.change(screen.getByRole("textbox", { name: "Encabezado" }), { target: { value: "Informe" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Título" }), { target: { value: "Mi título" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Numerar páginas" }));
    expect(view.container.querySelector(".page-furniture")?.textContent).toBe("Informe1 / 2");
    tool("Dibujar recorte"); drag([10, 20], [210, 320]);
    const manifest = await exportedManifest();
    expect(manifest.document_operations).toMatchObject({ header: "Informe", page_numbers: true, metadata: { title: "Mi título" } });
    expect(manifest.pages[0].crop.width).toBeCloseTo(200);
    expect(manifest.pages[1].crop).toBeUndefined();
  });

  it("imports several PDFs in order and moves between pages with the keyboard", async () => {
    mocks.openDialog.mockResolvedValueOnce(["uno.pdf", "dos.pdf"]);
    fireEvent.click(screen.getByRole("button", { name: "Importar PDF" }));
    await waitFor(() => expect(view.container.querySelectorAll(".page-thumbnail")).toHaveLength(6));
    fireEvent.keyDown(document.body, { key: "PageDown" });
    expect(screen.getByRole<HTMLInputElement>("textbox", { name: "Ir a la página" }).value).toBe("4");
    const { pages } = await exportedManifest();
    expect(pages.map((page) => page.source_path)).toEqual(["source.pdf", "source.pdf", "uno.pdf", "uno.pdf", "dos.pdf", "dos.pdf"]);
  });

  it("offers to open the exported file and its folder", async () => {
    await exportedManifest();
    act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "result", ok: true, output_files: ["C:/salida/output.pdf"] } })));
    fireEvent.click(await screen.findByRole("button", { name: "Abrir archivo" }));
    fireEvent.click(screen.getByRole("button", { name: "Abrir carpeta" }));
    expect(mocks.openFile).toHaveBeenCalledWith("C:/salida/output.pdf");
    expect(mocks.openPath).toHaveBeenCalledWith("C:/salida/output.pdf");
  });
});
