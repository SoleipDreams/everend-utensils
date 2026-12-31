// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const annotations = [
    { xref: 7, type: "Highlight", bounds: { x: 30, y: 40, width: 60, height: 12 }, text: "", author: "", color: "#ffff00", fill: null, opacity: 1, stroke_width: 1, can_edit_color: true, rects: [{ x: 30, y: 40, width: 60, height: 12 }] },
    { xref: 8, type: "Text", bounds: { x: 200, y: 40, width: 16, height: 16 }, text: "Revisar", author: "Ana", color: "#ffff00", fill: null, opacity: 1, stroke_width: 1, can_edit_color: true },
  ];
  const pages = Array.from({ length: 300 }, (_, index) => ({ id: `source-${index}`, source_index: index, width: 300, height: 400, rotation: 0, text_blocks: [], image_blocks: [], annotations: index ? [] : annotations }));
  const inspection = { path: "source.pdf", name: "source.pdf", fingerprint: "abc", pages, forms: [], signatures: [], fonts: [], metadata: {}, page_count: 300, image_count: 0, text_block_count: 0, size: 100, table_of_contents: [[1, "Inicio", 1], [1, "Final", 300]], has_xfa: false, encrypted: true };
  return { inspection, startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })), listeners: [] as Array<(event: { payload: unknown }) => void> };
});
vi.mock("../bridge", () => ({ authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: async () => ({ ok: true, document: mocks.inspection }), startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: { payload: unknown }) => void) => { mocks.listeners.push(handler); return () => {}; } }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(), save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ numPages: 300 }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: ({ hidden }: { hidden?: string }) => <div data-testid="pdf-canvas" data-hidden={hidden} /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 60_000 });
let view: ReturnType<typeof render>;
const tab = (label: string) => fireEvent.click(view.container.querySelector(`[role="tab"][aria-label="${label}"]`)!);
const button = (label: string) => view.container.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const rows = () => [...view.container.querySelectorAll<HTMLElement>(".bookmark-row")];
const currentPage = () => view.container.querySelector<HTMLInputElement>(".page-jump input")!.value;
type Manifest = { objects: Array<{ type: string; payload: Record<string, unknown> }>; document_operations: { bookmarks?: unknown }; export_options: Record<string, unknown> };
async function exportNow() {
  if (!view.container.querySelector('[role="dialog"]')) fireEvent.click(screen.getByText("Guardar como"));
  fireEvent.click(screen.getByText("Exportar PDF"));
  await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
  return mocks.startExport.mock.calls[0][3] as Manifest;
}

beforeEach(async () => {
  localStorage.clear();
  mocks.listeners.length = 0;
  mocks.startExport.mockClear();
  mocks.inspection.encrypted = true;
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  await waitFor(() => expect(view.container.querySelector(".page-stage")).not.toBeNull());
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("scanned pages", () => {
  it("offers to recognize the text only on a scanned page", async () => {
    expect(screen.queryByText("Reconocer texto")).toBeNull();
    cleanup();
    const recognize = vi.fn();
    const first = mocks.inspection.pages[0] as unknown as { image_blocks: unknown[] };
    first.image_blocks = [{ id: "scan", bounds: { x: 0, y: 0, width: 300, height: 400 } }];
    try {
      view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} onRecognizeText={recognize} />);
      await waitFor(() => expect(view.container.querySelector(".page-stage")).not.toBeNull(), { timeout: 10_000 });
      fireEvent.click(screen.getByText("Reconocer texto"));
      expect(recognize).toHaveBeenCalledTimes(1);
    } finally { first.image_blocks = []; }
  });
});

describe("protected copies", () => {
  it("warns about an unprotected copy and keeps the password out of storage", async () => {
    fireEvent.click(screen.getByText("Guardar como"));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(/quedará sin contraseña/)).toBeTruthy();
    fireEvent.click(dialog.getByLabelText("Word (.docx)"));
    fireEvent.click(dialog.getByLabelText("Proteger con contraseña"));
    expect(dialog.queryByText(/quedará sin contraseña/)).toBeNull();
    fireEvent.change(dialog.getByLabelText("Contraseña para abrir"), { target: { value: "s3creta" } });
    fireEvent.change(dialog.getByLabelText("Repite la contraseña"), { target: { value: "otra" } });
    fireEvent.click(dialog.getByText("Exportar PDF"));
    expect(mocks.startExport).not.toHaveBeenCalled();
    expect(dialog.getByRole("alert").textContent).toBe("Las contraseñas no coinciden.");
    fireEvent.change(dialog.getByLabelText("Repite la contraseña"), { target: { value: "s3creta" } });
    fireEvent.click(dialog.getByLabelText("Copiar texto e imágenes"));
    const manifest = await exportNow();
    expect(manifest.export_options).toMatchObject({ encryption: { user_password: "s3creta", allow_print: true, allow_copy: false, allow_modify: true }, post_actions: [] });
    act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "result", ok: true, output_files: ["C:/salida/output.pdf"] } })));
    expect(JSON.stringify({ ...localStorage })).toContain("everend-pdf-editor-draft");
    expect(JSON.stringify({ ...localStorage })).not.toContain("s3creta");
    fireEvent.click(screen.getByText("Guardar como"));
    fireEvent.click(screen.getByLabelText("Proteger con contraseña"));
    expect(screen.getByLabelText<HTMLInputElement>("Contraseña para abrir").value).toBe("");
  });

  it("does not send protection settings that were not chosen", async () => {
    const manifest = await exportNow();
    expect(manifest.export_options).not.toHaveProperty("encryption");
    expect(manifest.document_operations.bookmarks).toBeUndefined();
  });
});

describe("bookmarks and long documents", () => {
  it("goes to the page, creates only the visible pages and can show one at a time", async () => {
    expect(view.container.querySelectorAll(".page-stage").length).toBeLessThan(8);
    tab("Marcadores");
    fireEvent.click(rows()[1]);
    await waitFor(() => expect(currentPage()).toBe("300"));
    expect(view.container.querySelectorAll(".page-stage").length).toBeLessThan(8);
    fireEvent.click(button("Una página a la vez"));
    expect(view.container.querySelectorAll(".page-stage")).toHaveLength(1);
    expect(localStorage.getItem("everend-pdf-editor-view")).toBe("single");
  });

  it("follows the scroll to update the current page", () => {
    const workspace = view.container.querySelector<HTMLElement>(".pdf-page-workspace")!;
    workspace.scrollTop = 34 + 10 * (400 * 0.95 + 22) + 5;
    fireEvent.scroll(workspace);
    expect(currentPage()).toBe("11");
  });

  it("adds, renames, nests and undoes", async () => {
    tab("Marcadores");
    fireEvent.click(button("Añadir marcador en la página actual"));
    const input = screen.getByLabelText("Título del marcador");
    fireEvent.change(input, { target: { value: "Anexo" } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.keyDown(rows()[2], { key: "ArrowRight", altKey: true });
    fireEvent.keyDown(rows()[0], { key: "Delete" });
    expect(rows().map((row) => row.textContent)).toEqual(["Inicio1", "Final300"]);
    fireEvent.click(button("Deshacer"));
    const manifest = await exportNow();
    expect(manifest.document_operations.bookmarks).toEqual([{ title: "Inicio", level: 1, page_id: "source-0" }, { title: "Final", level: 1, page_id: "source-299" }, { title: "Anexo", level: 2, page_id: "source-0" }]);
  });
});

describe("existing annotations", () => {
  it("edits one, deletes another and hides the originals", async () => {
    tab("Anotaciones");
    fireEvent.click(screen.getByText("Revisar"));
    expect(screen.getByText("Autor: Ana")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Comentario"), { target: { value: "Listo" } });
    fireEvent.click(button("Seleccionar anotación: Resaltar"));
    fireEvent.change(screen.getByLabelText("Color"), { target: { value: "#00ff00" } });
    expect(view.container.querySelector(".object-edit_annotation .mark-line")).not.toBeNull();
    expect(view.container.querySelector('.page-stage [data-hidden="7"]')).not.toBeNull();
    fireEvent.click(screen.getByText("Eliminar anotación"));
    expect(button("Seleccionar anotación: Resaltar")).toBeNull();
    const manifest = await exportNow();
    expect(manifest.objects.map((item) => item.payload)).toMatchObject([{ xref: 8, action: "update", text: "Listo" }, { xref: 7, action: "delete" }]);
  });
});
