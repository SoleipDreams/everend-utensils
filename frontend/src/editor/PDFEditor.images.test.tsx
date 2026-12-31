// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const block = (text: string, y: number) => ({ text, bounds: { x: 30, y, width: 100, height: 11 }, origin: [30, y + 10], font: "ArialMT", font_xref: 10, size: 10, color: 0, flags: 0, paragraph_id: y });
  const image = (id: string, x: number) => ({ id, bounds: { x, y: 200, width: 80, height: 40 }, xref: 7, occurrences: 2, opacity: 1, tilted: false, blocked_actions: {} });
  const document = {
    path: "source.pdf", name: "source.pdf", fingerprint: "abc", forms: [], signatures: [], fonts: [], metadata: {}, page_count: 1, image_count: 2, text_block_count: 2, size: 100, table_of_contents: [], has_xfa: false, encrypted: false,
    pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: [block("uno dos uno", 40), block("Segundo", 80)], image_blocks: [image("back", 20), image("front", 190), { ...image("letters", 20), bounds: { x: 20, y: 300, width: 80, height: 40 }, xref: 9, occurrences: 1, blocked_actions: { move: { code: "clipped_by_text", message: "" }, crop: { code: "clipped_by_text", message: "" } } }] }],
  };
  return {
    openDialog: vi.fn(), invoke: vi.fn(async (command: string, _args?: unknown): Promise<unknown> => command === "store_pasted_image" ? "C:/app/pasted-images/pasted-1-2-0.png" : 0), drop: [] as Array<(event: { payload: unknown }) => void>,
    startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })),
    request: vi.fn(async (command: string, payload: { input_file: string }) => {
      if (command !== "preview_image") return { ok: true, document };
      if (payload.input_file.includes("rota")) throw new Error("archivo dañado");
      return { ok: true, preview: { data_uri: "data:image/png;base64,AA", width: 200, height: 100 } };
    }),
  };
});
vi.mock("../bridge", () => ({ authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]), requestBridge: mocks.request, startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {}, onDragDropEvent: async (handler: (event: { payload: unknown }) => void) => { mocks.drop.push(handler); return () => {}; } }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: mocks.openDialog, save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ loadingTask: { destroy: vi.fn() }, getPage: async () => { throw new Error("not rendered in tests"); } }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 30_000 });
let view: ReturnType<typeof render>;
const ZOOM = 0.95;
const undo = () => screen.getByRole<HTMLButtonElement>("button", { name: "Deshacer" });
const field = (name: string) => screen.getByRole<HTMLInputElement>("spinbutton", { name });
const selected = () => view.container.querySelector<HTMLElement>(".editor-object.selected");
const alertText = () => view.container.querySelector(".editor-notice")?.textContent || "";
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

beforeEach(async () => {
  if (!window.PointerEvent) window.PointerEvent = class extends MouseEvent {} as unknown as typeof PointerEvent;
  localStorage.clear();
  mocks.drop.length = 0;
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  vi.spyOn(document, "hasFocus").mockReturnValue(true);
  view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  await waitFor(() => expect(view.container.querySelectorAll(".image-hit-area")).toHaveLength(3));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });


const BACK = { x: 20, y: 200, width: 80, height: 40 };
const area = (index: number) => view.container.querySelectorAll(".image-hit-area")[index];
const pickImage = (index = 0, point: [number, number] = [60, 220]) => gesture(area(index), point, point);
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const overlay = () => view.container.querySelector<HTMLElement>(".pdf-page-workspace .editor-overlay")!;
const objects = () => view.container.querySelectorAll(".editor-object");
/** Everything the engine would receive. */
async function exported() {
  fireEvent.click(screen.getByText("Guardar como"));
  await waitFor(() => expect(screen.getByText<HTMLElement>("Exportar PDF").closest("button")!.disabled).toBe(false));
  fireEvent.click(screen.getByText("Exportar PDF"));
  await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
  const manifest = JSON.parse(JSON.stringify(mocks.startExport.mock.calls[0][3])) as { objects: Array<Record<string, unknown>> };
  return manifest.objects;
}
/** Page points become positions of the window, because jsdom gives the page no box. */
function layPage() {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    const page = this.classList.contains("editor-overlay") && this.closest(".pdf-page-workspace");
    return (page ? { left: 0, top: 0, right: 300 * ZOOM, bottom: 400 * ZOOM, width: 300 * ZOOM, height: 400 * ZOOM, x: 0, y: 0 } : { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 }) as DOMRect;
  });
}
const send = async (type: string, paths: string[], x: number, y: number) => act(async () => mocks.drop.forEach((handler) => handler({ payload: { type, paths, position: { x: x * ZOOM, y: y * ZOOM } } })));
function paste(files: File[], target: Element = document.body) {
  const event = new Event("paste", { bubbles: true, cancelable: true });
  Object.defineProperty(event, "clipboardData", { value: { files } });
  act(() => { target.dispatchEvent(event); });
}
const picture = (size = 4) => { const file = new File([new Uint8Array(4)], "image.png", { type: "image/png" }); Object.defineProperty(file, "arrayBuffer", { value: async () => new ArrayBuffer(4) }); Object.defineProperty(file, "size", { value: size }); return file; };
const REPLACED = { image_id: "back", original_bounds: BACK, action: "replace", path: "C:/fotos/nueva.png", fit: "fit", keep_proportion: true };

describe("replacing an image", () => {
  it("opens the picker with a double click and fits the new one without distortion", async () => {
    mocks.openDialog.mockResolvedValue("C:/fotos/nueva.png");
    pickImage(); pickImage();
    fireEvent.doubleClick(overlay());
    await waitFor(() => expect(button("Imagen completa").getAttribute("aria-pressed")).toBe("true"));
    fireEvent.click(button("Rellenar el hueco"));
    fireEvent.click(undo());
    expect(await exported()).toMatchObject([{ type: "edit_image", bounds: BACK, rotation: 0, payload: REPLACED }]);
  });

  it("fills the gap with one click", async () => {
    mocks.openDialog.mockResolvedValue("C:/fotos/nueva.png");
    pickImage();
    fireEvent.click(button("Reemplazar imagen"));
    fireEvent.click(await screen.findByRole("button", { name: "Rellenar el hueco" }));
    screen.getByText("Lo que no cabe en el hueco se corta.");
    expect((await exported())[0].payload).toEqual({ ...REPLACED, fit: "fill" });
  });

  it("takes a dropped file, in one undo step", async () => {
    layPage();
    await send("over", [], 60, 220);
    expect(view.container.querySelector(".drop-target")).not.toBeNull();
    await send("drop", ["C:/fotos/nueva.png"], 60, 220);
    await waitFor(() => expect(selected()).not.toBeNull());
    expect(view.container.querySelector(".drop-target")).toBeNull();
    fireEvent.click(undo());
    expect(undo().disabled).toBe(true);
    await send("drop", ["C:/fotos/nueva.png"], 60, 220);
    await waitFor(() => expect(selected()).not.toBeNull());
    expect(await exported()).toMatchObject([{ type: "edit_image", payload: REPLACED }]);
  });

  it("takes the picture of the clipboard when the image is selected", async () => {
    pickImage();
    paste([picture()]);
    await waitFor(() => expect(undo().disabled).toBe(false));
    expect(mocks.invoke).toHaveBeenCalledWith("store_pasted_image", expect.any(Uint8Array));
    expect(await exported()).toMatchObject([{ type: "edit_image", payload: { ...REPLACED, path: "C:/app/pasted-images/pasted-1-2-0.png" } }]);
  });
});

describe("adding an image", () => {
  it("adds what is dropped on an empty part, where it was dropped", async () => {
    layPage();
    await send("drop", ["C:/fotos/nueva.png"], 150, 120);
    await waitFor(() => expect(objects()).toHaveLength(1));
    const [item] = await exported() as Array<{ type: string; bounds: Record<string, number>; payload: object }>;
    expect(item).toMatchObject({ type: "image", rotation: 0, payload: { path: "C:/fotos/nueva.png", fit: "fit", keep_proportion: true } });
    expect(item.bounds.x + item.bounds.width / 2).toBeCloseTo(150);
    expect(item.bounds.y + item.bounds.height / 2).toBeCloseTo(120);
    expect(item.bounds.width / item.bounds.height).toBeCloseTo(2);
  });

  it("explains a drop outside the page", async () => {
    layPage();
    await send("drop", ["C:/fotos/nueva.png"], 900, 900);
    expect(alertText()).toContain("sobre una página");
    expect(objects()).toHaveLength(0);
  });

  it("adds a pasted picture when no image is selected, and leaves text fields alone", async () => {
    fireEvent.click(button("Texto"));
    fireEvent.pointerDown(overlay(), at(150, 120)); fireEvent.pointerUp(overlay(), at(150, 120));
    const input = screen.getAllByRole("spinbutton")[0];
    paste([picture()], input);
    expect(mocks.invoke).not.toHaveBeenCalledWith("store_pasted_image", expect.anything());
    paste([picture()]);
    await waitFor(() => expect(objects()).toHaveLength(2));
  });

  it("explains a picture that is too large without sending it", () => {
    paste([picture(41 * 1024 * 1024)]);
    expect(alertText()).toContain("40 MB");
    expect(mocks.invoke).not.toHaveBeenCalledWith("store_pasted_image", expect.anything());
  });
});

describe("changing an image", () => {
  it("crops with the handles and says that the hidden part is removed", async () => {
    pickImage();
    fireEvent.click(button("Cambiar todas"));
    fireEvent.click(button("Recortar imagen"));
    screen.getByText(/se elimina del PDF exportado/);
    const handle = view.container.querySelector('[data-crop="w"]')!;
    fireEvent.pointerDown(handle, at(20, 220)); fireEvent.pointerMove(handle, at(40, 220)); fireEvent.pointerUp(handle, at(40, 220));
    expect(field("Izquierda (%)").value).toBe("25");
    fireEvent.change(field("Abajo (%)"), { target: { value: "50" } });
    fireEvent.click(button("Aplicar recorte"));
    expect(button("Quitar recorte")).toBeTruthy();
    fireEvent.click(undo());
    expect(screen.queryByRole("button", { name: "Quitar recorte" })).toBeNull();
    fireEvent.click(button("Rehacer"));
    expect((await exported())[0].payload).toEqual({ image_id: "back", original_bounds: BACK, action: "move", scope: "all", crop: { left: 0.25, top: 0, right: 0, bottom: 0.5 } });
  });

  it("tells that a repeated image keeps the hidden part in the file, and Escape cancels", () => {
    pickImage();
    fireEvent.click(button("Recortar imagen"));
    screen.getByText(/la parte oculta sigue en el archivo/);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(view.container.querySelector(".image-cropper")).toBeNull();
    expect(selected()).not.toBeNull();
    expect(undo().disabled).toBe(true);
  });

  it("flips, turns and fades one image, or all of them", async () => {
    pickImage();
    screen.getByText(/aparece 2 veces/);
    fireEvent.click(button("Voltear en horizontal"));
    fireEvent.click(button("Girar a la derecha"));
    fireEvent.change(screen.getByRole("slider"), { target: { value: "0.5" } });
    expect(view.container.querySelector(".image-repeated-preview")).toBeNull();
    fireEvent.click(button("Cambiar todas"));
    expect(view.container.querySelectorAll(".image-repeated-preview")).toHaveLength(1);
    expect(await exported()).toMatchObject([{ rotation: 90, payload: { image_id: "back", original_bounds: BACK, action: "move", flip_x: true, opacity: 0.5, scope: "all" } }]);
  });

  it("crops, flips and fades a new image", async () => {
    mocks.openDialog.mockResolvedValue("C:/fotos/nueva.png");
    fireEvent.click(button("Imagen"));
    await waitFor(() => expect(objects()).toHaveLength(1));
    fireEvent.click(button("Voltear en vertical"));
    fireEvent.click(button("Recortar imagen"));
    fireEvent.change(await screen.findByRole("spinbutton", { name: "Arriba (%)" }), { target: { value: "50" } });
    fireEvent.keyDown(document.body, { key: "Enter" });
    fireEvent.click(button("Girar a la derecha"));
    fireEvent.change(screen.getByRole("slider"), { target: { value: "0.5" } });
    expect(await exported()).toMatchObject([{ type: "image", rotation: 90, style: { opacity: 0.5 }, payload: { path: "C:/fotos/nueva.png", fit: "fit", flip_y: true, crop: { left: 0, top: 0, right: 0.5, bottom: 0 } } }]);
  });

  it("explains what an image does not allow", () => {
    pickImage(2, [60, 320]);
    screen.getByText(/con la forma de unas letras/);
    for (const name of ["Recortar imagen", "Voltear en horizontal", "Girar a la derecha"]) expect(button(name).disabled).toBe(true);
    expect(button("Reemplazar imagen").disabled).toBe(false);
  });
});

describe("pictures of the clipboard", () => {
  it("cleans the old ones except those of the saved drafts", async () => {
    cleanup();
    mocks.invoke.mockClear();
    const { DRAFT_PREFIX } = await import("./drafts");
    localStorage.setItem(`${DRAFT_PREFIX}x`, JSON.stringify({ path: "C:\\app\\pasted-images\\pasted-5-6-1.png" }));
    view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
    await waitFor(() => expect(mocks.invoke).toHaveBeenCalledWith("clean_pasted_images", { keep: ["pasted-5-6-1.png"] }));
  });
});
