// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => {
  const inspection = {
    path: "source.pdf", name: "source.pdf", fingerprint: "abc", pages: [{ id: "source-0", source_index: 0, width: 300, height: 400, rotation: 0, text_blocks: [], image_blocks: [] }], forms: [], fonts: [], metadata: {},
    signatures: [{ field_name: "Firma1", page_index: 0, signed: true }, { field_name: "Cliente", page_index: 0, signed: false }],
    page_count: 1, image_count: 0, text_block_count: 0, size: 100, table_of_contents: [], has_xfa: false, encrypted: false,
  };
  const ana = { field_name: "Firma1", page_index: 0, signed: true, signer: "Ana Pérez", signed_at: "2026-03-05T10:00:00+00:00", status: "intact", certification: null };
  return { inspection, ana, check: {} as Record<string, unknown>, requests: [] as Array<{ command: string; payload: Record<string, unknown> }>, startExport: vi.fn(async (..._args: unknown[]) => ({ ok: true })), listeners: [] as Array<(event: { payload: unknown }) => void> };
});
vi.mock("../bridge", () => ({
  authorizePdfPath: async (path: string) => path, readPdfBytes: async () => new Uint8Array([1]),
  requestBridge: async (command: string, payload: Record<string, unknown>) => {
    mocks.requests.push({ command, payload });
    return command === "check_pdf_signatures" ? { ok: true, signature_check: mocks.check } : { ok: true, document: mocks.inspection };
  },
  startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: { payload: unknown }) => void) => { mocks.listeners.push(handler); return () => {}; } }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: async () => "C:/certs/mio.p12", save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ numPages: 1 }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 60_000 });

async function openDialog() {
  fireEvent.click(screen.getByText("Guardar como"));
  await waitFor(() => expect(screen.getByText<HTMLElement>("Exportar PDF").closest("button")!.disabled).toBe(false));
  return within(screen.getByRole("dialog"));
}
const sent = () => ({ manifest: mocks.startExport.mock.calls[0][3] as { export_options: Record<string, unknown> }, signature: mocks.startExport.mock.calls[0][5] as Record<string, unknown> | undefined });
const affected = { kept: [], affected: [mocks.ana], can_sign: true, can_add_stamp: true };
const kept = { kept: [mocks.ana], affected: [], can_sign: true, can_add_stamp: true };

beforeEach(async () => {
  localStorage.clear();
  mocks.listeners.length = 0; mocks.requests.length = 0;
  mocks.startExport.mockClear();
  mocks.check = affected;
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  const view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  await waitFor(() => expect(view.container.querySelector(".page-stage")).not.toBeNull());
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("signatures that the changes invalidate", () => {
  it("names them and does not export until the person chooses", async () => {
    const dialog = await openDialog();
    dialog.getByText("Tus cambios invalidan estas firmas");
    dialog.getByText("Ana Pérez");
    expect(dialog.getByText(/2026/)).toBeTruthy();
    expect(dialog.queryByLabelText("Activar firma digital PAdES")).toBeNull();
    fireEvent.click(dialog.getByText("Exportar PDF"));
    expect(dialog.getByText("Elige qué hacer con las firmas que tus cambios invalidan.")).toBeTruthy();
    expect(mocks.startExport).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("radio", { name: /Quitarlas de la copia/ }));
    fireEvent.click(dialog.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().manifest.export_options.signatures).toBe("remove");
    expect(sent().signature).toBeUndefined();
  });

  it("signs again only with a certificate that the person picks, and forgets its password", async () => {
    const dialog = await openDialog();
    fireEvent.click(dialog.getByRole("radio", { name: /Quitarlas y firmar con mi certificado/ }));
    fireEvent.click(dialog.getByText("Exportar PDF"));
    expect(mocks.startExport).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByText("Certificado P12/PFX"));
    await dialog.findByText("mio.p12");
    const password = dialog.getByLabelText<HTMLInputElement>("Contraseña");
    fireEvent.change(password, { target: { value: "cl4ve" } });
    fireEvent.click(dialog.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().manifest.export_options.signatures).toBe("remove");
    expect(sent().signature).toMatchObject({ enabled: true, certificate_path: "C:/certs/mio.p12", password: "cl4ve", visible: true, stamp_label: "Firmado digitalmente por" });
    expect(sent().signature).not.toHaveProperty("field_name");
    await waitFor(() => expect(dialog.getByLabelText<HTMLInputElement>("Contraseña").value).toBe(""));
    expect(JSON.stringify(mocks.requests)).not.toContain("cl4ve");
    expect(JSON.stringify({ ...localStorage })).not.toContain("cl4ve");
    act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "result", ok: true, output_files: ["C:/salida/output.pdf"], signature: { warnings: ["key_usage"] } } })));
    expect(screen.getByRole("status").textContent).toContain("Otros programas podrían rechazar la firma");
    const again = await openDialog();
    expect(again.queryByText("mio.p12")).toBeNull();
  });
});

describe("signatures that are kept", () => {
  it("says so, asks nothing and lets the person sign in a waiting field", async () => {
    mocks.check = kept;
    const dialog = await openDialog();
    dialog.getByText("Estas firmas se conservan");
    dialog.getByText("Sin cambios desde que se firmó");
    expect(dialog.queryByRole("radio", { name: /Quitarlas/ })).toBeNull();
    fireEvent.click(dialog.getByLabelText("Activar firma digital PAdES"));
    fireEvent.click(dialog.getByText("Certificado P12/PFX"));
    await dialog.findByText("mio.p12");
    fireEvent.change(dialog.getByLabelText("Dónde firmar"), { target: { value: "Cliente" } });
    fireEvent.change(dialog.getByLabelText(/TSA/), { target: { value: "http://tsa.example.com" } });
    dialog.getByText(/la conexión no va cifrada/);
    fireEvent.click(dialog.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().manifest.export_options).not.toHaveProperty("signatures");
    expect(sent().signature).toMatchObject({ field_name: "Cliente", tsa_url: "http://tsa.example.com" });
  });

  it("does not offer to sign a document certified without changes", async () => {
    mocks.check = { ...kept, can_sign: false, can_add_stamp: false };
    const dialog = await openDialog();
    dialog.getByText(/no admite ningún cambio/);
    expect(dialog.getByLabelText<HTMLInputElement>("Activar firma digital PAdES").disabled).toBe(true);
  });

  it("asks for an invisible signature when the certification requires it", async () => {
    mocks.check = { ...kept, can_add_stamp: false };
    const dialog = await openDialog();
    fireEvent.click(dialog.getByLabelText("Activar firma digital PAdES"));
    fireEvent.click(dialog.getByText("Certificado P12/PFX"));
    await dialog.findByText("mio.p12");
    fireEvent.click(dialog.getByText("Exportar PDF"));
    expect(mocks.startExport).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByLabelText("Firma visible"));
    fireEvent.click(dialog.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().signature).toMatchObject({ visible: false });
  });
});
