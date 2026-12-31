// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  if (typeof window !== "undefined") Object.assign(window, { __TAURI_INTERNALS__: {} });
  const tool = (operation_id: string, extensions: string[], extra = {}) => ({ operation_id, label: operation_id, category: "PDF", description: "", extensions, min_files: 1, max_files: null, parameters: [], dependency_hint: null, execution_mode: "batch", batch_mode: "each", ...extra });
  const tools = [
    tool("extract_images", [".pdf"], { parameters: ["group_by_file", "skip_duplicates", "min_size"] }),
    tool("merge_pdfs", [".pdf"], { min_files: 2, batch_mode: "combine" }),
    tool("images_to_pdf", [".png"], { batch_mode: "combine" }), tool("audio_to_text", [".mp3"]), tool("convert_video", [".mp4"]),
    ...Array.from({ length: 12 }, (_, index) => tool(`other_${index}`, [".zzz"])),
  ];
  return { tools, start: vi.fn(), drop: null as null | ((event: unknown) => void), bridge: null as null | ((event: unknown) => void), ids: 0 };
});
vi.mock("../bridge", () => ({
  requestBridge: async (command: string) => command === "list_tools" ? { ok: true, tools: mocks.tools } : command === "list_image_formats" ? { ok: true, formats: [{ format: "PNG", extension: ".png", label: "PNG" }] } : command === "get_output_settings" ? { ok: true, output_settings: { output_folder: "out", create_subfolders: true } } : { ok: true },
  audioDependencies: async () => ({ ok: true, dependencies: [] }), videoDependencies: async () => ({ ok: true, dependencies: [] }),
  expandPaths: async (paths: string[]) => ({ files: paths.flatMap((path) => path === "folder" ? ["folder/c.pdf"] : [path]).map((path) => ({ path, name: path, size_bytes: 10, extension: "" })), skipped: 0, truncated: false }),
  startOperation: mocks.start, createRequestId: () => `job-${++mocks.ids}`, cancelOperation: vi.fn(), engineDiagnostics: vi.fn(), openFile: vi.fn(), openPath: vi.fn(), openExternal: vi.fn(), installAudioDependencies: vi.fn(), installVideoDependencies: vi.fn(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: unknown) => void) => { mocks.bridge = handler; return () => {}; } }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onDragDropEvent: async (handler: (event: unknown) => void) => { mocks.drop = handler; return () => {}; } }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));
import App from "../App";

const drop = (paths: string[]) => act(async () => { mocks.drop?.({ payload: { type: "drop", paths } }); });
const emit = (payload: object) => act(async () => { mocks.bridge?.({ payload: { id: `job-${mocks.ids}`, ...payload } }); });

beforeEach(async () => {
  localStorage.setItem("everend-language", "es");
  mocks.start.mockReset().mockResolvedValue({ ok: true });
  render(<App />);
  await screen.findByRole("button", { name: "Elegir carpeta" });
});
afterEach(cleanup);

describe("working with several files", () => {
  it("adds dropped folders, reports each file and retries only the failed one", async () => {
    await drop(["a.pdf", "b.pdf"]);
    fireEvent.click(await screen.findByRole("button", { name: /Extraer imágenes/ }));
    await screen.findByText(/Se procesarán 2 archivos por separado/);
    await drop(["folder"]);
    await screen.findByText(/Se procesarán 3 archivos por separado/);
    fireEvent.click(screen.getByLabelText(/Una carpeta por archivo/));
    fireEvent.click(screen.getByRole("button", { name: "Ejecutar operación" }));
    await waitFor(() => expect(mocks.start).toHaveBeenCalledTimes(1));
    expect(mocks.start.mock.calls[0].slice(2)).toEqual([["a.pdf", "b.pdf", "folder/c.pdf"], { group_by_file: false, skip_duplicates: true, min_size: 0 }]);

    await emit({ type: "item", index: 0, file: "a.pdf", status: "completed", output_files: ["a1.png"] });
    screen.getByText("1 de 3");
    const items = [{ input: "a.pdf", status: "completed", output_files: ["a1.png"] }, { input: "b.pdf", status: "failed", output_files: [], error: "PDF dañado" }, { input: "folder/c.pdf", status: "completed", output_files: ["c1.png"] }];
    await emit({ type: "result", ok: true, output_files: ["a1.png", "c1.png"], metadata: { items, failed_count: 1 } });
    screen.getByText("2 de 3 archivos completados");
    screen.getByText("PDF dañado");

    fireEvent.click(screen.getByRole("button", { name: "Reintentar el que no terminó" }));
    await waitFor(() => expect(mocks.start).toHaveBeenCalledTimes(2));
    expect(mocks.start.mock.calls[1][2]).toEqual(["b.pdf"]);
    await emit({ type: "result", ok: true, output_files: ["b1.png"], metadata: { items: [{ input: "b.pdf", status: "completed", output_files: ["b1.png"] }] } });
    screen.getByText("3 de 3 archivos completados");
  });

  it("keeps the finished files when the job is cancelled", async () => {
    await drop(["a.pdf", "b.pdf"]);
    fireEvent.click(await screen.findByRole("button", { name: /Extraer imágenes/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Ejecutar operación" }));
    await emit({ type: "item", index: 0, file: "a.pdf", status: "completed", output_files: ["a1.png"] });
    await emit({ type: "error", ok: false, reason: "Trabajo cancelado." });
    screen.getByText("1 de 2 archivos completados");
    screen.getByText("a1.png", { selector: "small" });
  });

  it("offers to continue by type when the selection is mixed", async () => {
    await drop(["a.pdf", "b.pdf", "c.png"]);
    fireEvent.click(await screen.findByRole("button", { name: "Continuar con 2 PDF" }));
    const list = screen.getByRole("region", { name: "Archivos seleccionados" });
    expect(within(list).queryByText("c.png")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Fusionar PDFs/ }));
    await screen.findByText("Los 2 archivos se unirán en uno solo, en este orden.");
    fireEvent.click(screen.getByRole("button", { name: "Quitar a.pdf" }));
    expect((screen.getByRole("button", { name: "Ejecutar operación" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
