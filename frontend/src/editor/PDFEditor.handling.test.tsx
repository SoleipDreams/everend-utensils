// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const block = (text: string, y: number) => ({ text, bounds: { x: 30, y, width: 100, height: 11 }, origin: [30, y + 10], font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: y });
  const image = (id: string, x: number) => ({ id, bounds: { x, y: 200, width: 80, height: 40 } });
  const document = {
    path: "source.pdf", name: "source.pdf", fingerprint: "abc", forms: [], signatures: [], fonts: [], metadata: {}, page_count: 1, image_count: 2, text_block_count: 2, size: 100, table_of_contents: [], has_xfa: false, encrypted: false,
    pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: [block("uno dos uno", 40), block("Segundo", 80)], image_blocks: [image("back", 50), image("front", 90)] }],
  };
  return {
    openDialog: vi.fn(), drop: [] as Array<(event: { payload: unknown }) => void>,
    startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })),
    request: vi.fn(async (command: string, payload: { input_file: string }) => {
      if (command !== "preview_image") return { ok: true, document };
      if (payload.input_file.includes("rota")) throw new Error("archivo dañado");
      return { ok: true, preview: { data_uri: "data:image/png;base64,AA", width: 200, height: 100 } };
    }),
  };
});
vi.mock("../bridge", () => ({ authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: mocks.request, startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {}, onDragDropEvent: async (handler: (event: { payload: unknown }) => void) => { mocks.drop.push(handler); return () => {}; } }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: mocks.openDialog, save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ loadingTask: { destroy: vi.fn() }, getPage: async () => { throw new Error("not rendered in tests"); } }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 30_000 });
let view: ReturnType<typeof render>;
const ZOOM = 0.95;
const paragraphs = () => screen.getAllByRole("button", { name: "Seleccionar párrafo para editar" });
const editor = () => screen.getByRole<HTMLElement>("textbox", { name: "Editar párrafo" });
const noEditor = () => expect(screen.queryByRole("textbox", { name: "Editar párrafo" })).toBeNull();
const undo = () => screen.getByRole<HTMLButtonElement>("button", { name: "Deshacer" });
const field = (name: string) => screen.getByRole<HTMLInputElement>("spinbutton", { name });
const selected = () => view.container.querySelector<HTMLElement>(".editor-object.selected");
const alertText = () => view.container.querySelector(".editor-notice")?.textContent || "";
const key = (target: Element, init: object) => fireEvent.keyDown(target, init);
function type(text: string) { editor().querySelector("span")!.textContent = text; fireEvent.input(editor()); }
/** jsdom reports an empty page box, so page point = page centre + client offset / zoom. */
const at = (x: number, y: number, more: object = {}) => ({ button: 0, clientX: (x - 150) * ZOOM, clientY: (y - 200) * ZOOM, ...more });
function gesture(target: Element, from: [number, number], to: [number, number], more: object = {}) {
  fireEvent.pointerDown(target, at(...from, more));
  // The page may put the selected object under the pointer, and events bubble from it.
  const moving = selected() || target;
  const end = target.isConnected && !target.classList.contains("image-hit-area") ? target : moving;
  if (from[0] !== to[0] || from[1] !== to[1]) fireEvent.pointerMove(end, at(...to, more));
  fireEvent.pointerUp(end, at(...to, more));
}
const pickImage = (index: number) => { const area = view.container.querySelectorAll(".image-hit-area")[index]; gesture(area, [60, 210], [60, 210]); };
const box = () => ["X", "Y", "Ancho", "Alto"].map((name) => Number(field(name).value));

beforeEach(async () => {
  if (!window.PointerEvent) window.PointerEvent = class extends MouseEvent {} as unknown as typeof PointerEvent;
  localStorage.clear();
  mocks.drop.length = 0;
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  vi.spyOn(document, "hasFocus").mockReturnValue(true);
  view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  await screen.findAllByRole("button", { name: "Seleccionar párrafo para editar" });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("changing text on the page", () => {
  it("opens with one click and leaves nothing behind when nothing changed", () => {
    fireEvent.click(paragraphs()[0]);
    expect(editor().textContent).toBe("uno dos uno");
    expect(view.container.textContent).toContain("Esc: cancelar");
    fireEvent.blur(editor());
    noEditor();
    expect(undo().disabled).toBe(true);
    expect(view.container.textContent).not.toContain("source.pdf *");
  });

  it("cancels with Escape and accepts with Ctrl+Enter in a single undo step", () => {
    fireEvent.click(paragraphs()[0]);
    type("borrador"); type("borrador dos");
    expect(undo().disabled).toBe(false);
    key(editor(), { key: "Escape" });
    noEditor();
    expect(undo().disabled).toBe(true);

    fireEvent.click(paragraphs()[0]);
    expect(editor().textContent).toBe("uno dos uno");
    type("nuevo"); type("nuevo texto");
    key(editor(), { key: "Enter", ctrlKey: true });
    noEditor();
    expect(view.container.querySelector(".object-edit_text")?.textContent).toContain("nuevo texto");
    fireEvent.click(undo());
    expect(undo().disabled).toBe(true);
    expect(view.container.querySelector(".object-edit_text")).toBeNull();
  });

  it("keeps the caret when an edited paragraph is clicked again", () => {
    fireEvent.click(paragraphs()[0]);
    type("cambiado");
    key(editor(), { key: "Enter", ctrlKey: true });
    const box = selected()!;
    fireEvent.pointerDown(box, at(50, 45));
    expect(editor().textContent).toBe("cambiado");
    // The browser takes the focus away unless the press on the box is stopped.
    expect(fireEvent.mouseDown(box, at(50, 45))).toBe(false);
    expect(fireEvent.mouseDown(editor(), at(50, 45))).toBe(true);
  });

  it("does not count text that ends as it was", () => {
    fireEvent.click(paragraphs()[0]);
    type("otro"); type("uno dos uno");
    fireEvent.blur(editor());
    expect(undo().disabled).toBe(true);
  });

  it("goes to the next and previous paragraph with Tab", () => {
    fireEvent.click(paragraphs()[0]);
    type("cambiado");
    key(editor(), { key: "Tab" });
    expect(editor().textContent).toBe("Segundo");
    key(editor(), { key: "Tab", shiftKey: true });
    expect(editor().textContent).toBe("cambiado");
    key(editor(), { key: "Escape" });
    // Cancelling the second visit does not take back what was accepted in the first one.
    expect(view.container.querySelector(".object-edit_text")?.textContent).toContain("cambiado");
  });
});

describe("images and objects", () => {
  it("selects and moves an image in one gesture and undoes it in one step", () => {
    pickImage(0);
    expect(box()).toEqual([50, 200, 80, 40]);
    expect(undo().disabled).toBe(true);
    key(document.body, { key: "Escape" });
    gesture(view.container.querySelectorAll(".image-hit-area")[0], [60, 210], [80, 250]);
    expect(box()[0]).toBeCloseTo(70);
    expect(box()[1]).toBeCloseTo(240);
    fireEvent.click(undo());
    expect(undo().disabled).toBe(true);
  });

  it("does not move an image because the hand trembles", () => {
    gesture(view.container.querySelectorAll(".image-hit-area")[0], [60, 210], [61, 211]);
    expect(box()).toEqual([50, 200, 80, 40]);
    expect(undo().disabled).toBe(true);
  });

  it("keeps the proportions from a corner, frees them with Shift and stretches from a side", () => {
    const resize = (corner: string, to: [number, number], more = {}) => gesture(view.container.querySelector(`.resize-handle.${corner}`)!, [130, 240], to, more);
    pickImage(0);
    resize("se", [170, 240]);
    expect(box()[2] / box()[3]).toBeCloseTo(2, 1);
    expect(box()[2]).toBeGreaterThan(80);
    fireEvent.click(undo());
    pickImage(0);
    resize("se", [170, 250], { shiftKey: true });
    expect(box().slice(2).map(Math.round)).toEqual([120, 50]);
    fireEvent.click(undo());
    pickImage(0);
    resize("e", [150, 300]);
    expect(box().slice(2).map(Math.round)).toEqual([100, 40]);
    fireEvent.click(screen.getByRole("button", { name: "Restaurar proporciones" }));
    return waitFor(() => expect(box().slice(2).map(Math.round)).toEqual([100, 50]));
  });

  it("changes width and height together while they are linked", () => {
    pickImage(0);
    fireEvent.focus(field("Ancho"));
    fireEvent.change(field("Ancho"), { target: { value: "120" } });
    expect(box().slice(2)).toEqual([120, 60]);
    fireEvent.click(screen.getByRole("button", { name: "Vincular ancho y alto" }));
    fireEvent.focus(field("Alto"));
    fireEvent.change(field("Alto"), { target: { value: "30" } });
    expect(box().slice(2)).toEqual([120, 30]);
  });

  it("reaches the image below with another click or with Alt+click", () => {
    gesture(view.container.querySelectorAll(".image-hit-area")[1], [100, 220], [100, 220]);
    expect(box()[0]).toBe(90);
    gesture(selected()!, [100, 220], [100, 220]);
    expect(box()[0]).toBe(50);
    fireEvent.pointerDown(selected()!, at(100, 220, { altKey: true }));
    expect(box()[0]).toBe(90);
    expect(undo().disabled).toBe(true);
  });
});

describe("explanations", () => {
  it("tells why an original image cannot be copied until something else is selected", () => {
    pickImage(0);
    key(document.body, { key: "c", ctrlKey: true });
    expect(alertText()).toContain("Todavía no se puede copiar una imagen original");
    pickImage(0);
    expect(alertText()).toBe("");
  });

  it("tells why a dropped file is not accepted", () => {
    const drop = (path: string) => act(() => mocks.drop.forEach((handler) => handler({ payload: { type: "drop", paths: [path], position: { x: 0, y: 0 } } })));
    drop("C:\\datos\\notas.docx");
    expect(alertText()).toContain("notas.docx");
    expect(alertText()).toContain("PNG");
    drop("otro.pdf");
    expect(alertText()).toContain("Importar PDF");
  });

  it("tells that an image cannot be read", async () => {
    mocks.openDialog.mockResolvedValueOnce("rota.png");
    fireEvent.click(screen.getByRole("button", { name: "Imagen" }));
    await waitFor(() => expect(alertText()).toContain("rota.png"));
    expect(alertText()).toContain("archivo dañado");
    expect(undo().disabled).toBe(true);
  });
});

describe("reviewing the matches", () => {
  it("replaces the accepted ones in one undo step and keeps the skipped ones", async () => {
    key(document.body, { key: "f", ctrlKey: true });
    fireEvent.change(screen.getByRole("textbox", { name: "Buscar en el documento" }), { target: { value: "uno" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Reemplazar con" }), { target: { value: "tres" } });
    fireEvent.click(screen.getByRole("button", { name: "Revisar resultados" }));
    const list = screen.getByRole("region", { name: "Revisar resultados" });
    expect(within(list).getAllByRole("checkbox")).toHaveLength(2);
    fireEvent.click(within(list).getAllByRole("checkbox")[0]);
    fireEvent.click(screen.getByRole("button", { name: "Reemplazar 1" }));
    await waitFor(() => expect(view.container.querySelector(".object-edit_text")?.textContent).toContain("uno dos tres"));
    expect(within(list).getAllByRole<HTMLInputElement>("checkbox").map((item) => item.checked)).toEqual([false]);
    fireEvent.click(undo());
    expect(undo().disabled).toBe(true);
  });

  it("offers the case and the whole word", () => {
    key(document.body, { key: "f", ctrlKey: true });
    fireEvent.change(screen.getByRole("textbox", { name: "Buscar en el documento" }), { target: { value: "UNO" } });
    expect(screen.getByText("1 / 2")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Distinguir mayúsculas" }));
    expect(screen.getByText("Sin resultados")).toBeTruthy();
  });
});
