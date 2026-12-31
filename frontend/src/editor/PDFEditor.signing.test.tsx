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
    if (command === "list_certificates") return { ok: true, certificate_list: { available: true, reason: null, certificates: [{ id: "ab12", name: "Ana Pérez", issuer: "Entidad", valid_from: "2026-01-01T12:00:00+00:00", valid_to: "2030-01-01T12:00:00+00:00", status: "valid", purpose: "signature", key_place: "card" }] } };
    if (command === "preview_image") return { ok: true, preview: { data_uri: "data:image/png;base64,AA", width: 200, height: 100 } };
    return command === "check_pdf_signatures" ? { ok: true, signature_check: mocks.check } : { ok: true, document: mocks.inspection };
  },
  startEditorExport: mocks.startExport, cancelOperation: vi.fn(), createRequestId: () => "request-id", openPath: vi.fn(), openFile: vi.fn(),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: { payload: unknown }) => void) => { mocks.listeners.push(handler); return () => {}; } }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ onCloseRequested: async () => () => {} }) }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: async (options: { filters: Array<{ name: string }> }) => options.filters[0].name === "Images" ? "C:/yo/firma.png" : "C:/certs/mio.p12", save: async () => "output.pdf" }));
vi.mock("pdfjs-dist", () => ({ GlobalWorkerOptions: {}, getDocument: () => ({ promise: Promise.resolve({ numPages: 1 }), destroy: vi.fn() }) }));
vi.mock("./PDFCanvas", () => ({ PDFCanvas: () => <div data-testid="pdf-canvas" /> }));
import PDFEditor from "./PDFEditor";

vi.setConfig({ testTimeout: 60_000 });

type Dialog = ReturnType<typeof within>;
const dialogNow = (name: string) => within(screen.getByRole("dialog", { name }));
async function openExport() {
  fireEvent.click(screen.getByText("Guardar como"));
  await waitFor(() => expect(screen.getByText<HTMLElement>("Exportar PDF").closest("button")!.disabled).toBe(false));
  return within(screen.getByRole("dialog"));
}
async function openWindow() {
  fireEvent.click(screen.getByText("Ver firmas"));
  const dialog = dialogNow("Firmas");
  await waitFor(() => expect(dialog.queryByText(/Comprobando/)).toBeNull());
  return dialog;
}
async function chooseCertificate(dialog: Dialog, password = "cl4ve") {
  fireEvent.click(dialog.getByText("Elegir archivo de certificado"));
  await dialog.findByText("mio.p12");
  fireEvent.change(dialog.getByLabelText("Contraseña"), { target: { value: password } });
}
const enable = (dialog: Dialog) => fireEvent.click(dialog.getByRole("checkbox", { name: /Firmar con mi certificado/ }));
const signNow = (dialog: Dialog) => dialog.getByText("Firmar y guardar como…").closest("button")!;
const sent = (call = 0) => ({ manifest: mocks.startExport.mock.calls[call][3] as { export_options: Record<string, unknown>; objects: Array<Record<string, unknown>> }, signature: mocks.startExport.mock.calls[call][5] as Record<string, unknown> | undefined });
const affected = { kept: [], affected: [mocks.ana], can_sign: true, can_add_stamp: true };
const kept = { kept: [mocks.ana], affected: [], can_sign: true, can_add_stamp: true };
let view: ReturnType<typeof render>;

beforeEach(async () => {
  if (!window.PointerEvent) window.PointerEvent = class extends MouseEvent {} as unknown as typeof PointerEvent;
  localStorage.clear();
  mocks.listeners.length = 0; mocks.requests.length = 0;
  mocks.startExport.mockClear();
  mocks.check = kept;
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => null);
  view = render(<PDFEditor path="source.pdf" language="es" onClose={() => {}} />);
  await waitFor(() => expect(view.container.querySelector(".page-stage")).not.toBeNull());
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("export dialog", () => {
  it("names the signatures that are lost and does not export until the person chooses", async () => {
    mocks.check = affected;
    const dialog = await openExport();
    dialog.getByText("Tus cambios invalidan estas firmas");
    dialog.getByText("Ana Pérez");
    expect(dialog.queryByLabelText("Contraseña")).toBeNull();
    fireEvent.click(dialog.getByText("Exportar PDF"));
    dialog.getByText("Elige qué hacer con las firmas que tus cambios invalidan.");
    expect(mocks.startExport).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("radio", { name: /Quitarlas de la copia/ }));
    fireEvent.click(dialog.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().manifest.export_options.signatures).toBe("remove");
    expect(sent().signature).toBeUndefined();
  });

  it("opens the window to complete the new signature and comes back", async () => {
    mocks.check = affected;
    const dialog = await openExport();
    fireEvent.click(dialog.getByRole("radio", { name: /Quitarlas y firmar con mi certificado/ }));
    fireEvent.click(dialog.getByText("Exportar PDF"));
    expect(mocks.startExport).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByText("Firmas…"));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    await chooseCertificate(dialogNow("Firmas"));
    fireEvent.click(dialogNow("Firmas").getByText("Listo"));
    const back = within(screen.getByRole("dialog"));
    back.getByText("La copia se firmará con mio.p12.");
    fireEvent.click(back.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().manifest.export_options.signatures).toBe("remove");
    expect(sent().signature).toMatchObject({ enabled: true, source: "file", certificate_path: "C:/certs/mio.p12", password: "cl4ve", visible: true, page_index: 0, stamp_label: "Firmado digitalmente por" });
    expect(sent().signature).not.toHaveProperty("field_name");
  });
});

describe("signature window", () => {
  it("shows who signed, without claiming validity, and both certificate sources", async () => {
    const dialog = await openWindow();
    dialog.getByText("Firmas de este documento");
    dialog.getByText("Solo dibujo, no es una firma digital");
    enable(dialog);
    dialog.getByText("Archivo de certificado (.pfx o .p12)");
    dialog.getByRole("radio", { name: "Certificado de Windows, DNIe o token" });
    expect(mocks.requests.some((request) => request.command === "list_certificates")).toBe(false);
    expect(view.container.textContent).not.toMatch(/validez legal garantizada|firma válida/i);
  });

  it("signs with a certificate of Windows, chosen by its fingerprint and without a password", async () => {
    const dialog = await openWindow();
    enable(dialog);
    await chooseCertificate(dialog);
    fireEvent.click(dialog.getByRole("radio", { name: "Certificado de Windows, DNIe o token" }));
    expect(dialog.queryByLabelText("Contraseña")).toBeNull();
    await waitFor(() => expect((dialog.getByRole("radio", { name: /Ana Pérez/ }) as HTMLInputElement).checked).toBe(true));
    fireEvent.click(signNow(dialog));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().signature).toMatchObject({ enabled: true, source: "windows", certificate_id: "ab12" });
    expect(sent().signature).not.toHaveProperty("password");
    expect(sent().signature).not.toHaveProperty("certificate_path");
    act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "error", reason: "Se canceló la petición del PIN, así que no se firmó." } })));
    expect(view.container.textContent + document.body.textContent!).toContain("Se canceló la petición del PIN");
  });

  it("keeps the focus inside, and Escape discards what was typed", async () => {
    const opener = screen.getByText("Ver firmas").closest("button")!;
    opener.focus();
    const dialog = await openWindow();
    const element = screen.getByRole("dialog");
    expect(document.activeElement).toBe(element);
    fireEvent.keyDown(element, { key: "Tab", shiftKey: true });
    const last = document.activeElement!;
    expect(element.contains(last)).toBe(true);
    fireEvent.keyDown(last, { key: "Tab" });
    expect(element.contains(document.activeElement)).toBe(true);
    expect(document.activeElement).not.toBe(last);
    enable(dialog);
    await chooseCertificate(dialog);
    fireEvent.keyDown(element, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect((await openWindow()).queryByText("mio.p12")).toBeNull();
  });

  it("signs, forgets the password and never stores it", async () => {
    const dialog = await openWindow();
    enable(dialog);
    expect(signNow(dialog).disabled).toBe(true);
    await chooseCertificate(dialog);
    fireEvent.click(signNow(dialog));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().signature).toMatchObject({ password: "cl4ve", visible: true });
    expect(sent().manifest.export_options).not.toHaveProperty("signatures");
    fireEvent.keyDown(document.body, { key: "s", ctrlKey: true });
    expect(JSON.stringify(mocks.requests)).not.toContain("cl4ve");
    expect(JSON.stringify(sent().manifest)).not.toContain("cl4ve");
    expect(JSON.stringify({ ...localStorage })).not.toContain("cl4ve");
    act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "error", reason: "contraseña incorrecta" } })));
    fireEvent.click(await screen.findByText("Firmas…"));
    const again = dialogNow("Firmas");
    expect(again.getByLabelText<HTMLInputElement>("Contraseña").value).toBe("");
    again.getByText(/Escribe otra vez la contraseña/);
    expect(signNow(again).disabled).toBe(true);
  });

  it("tells after signing what other programs could reject, and starts clean", async () => {
    const dialog = await openWindow();
    enable(dialog);
    await chooseCertificate(dialog);
    fireEvent.click(signNow(dialog));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    act(() => mocks.listeners.forEach((listener) => listener({ payload: { id: "request-id", type: "result", ok: true, output_files: ["C:/salida/output.pdf"], signature: { warnings: ["key_usage"] } } })));
    expect(screen.getByRole("status").textContent).toContain("Otros programas podrían rechazar la firma");
    expect((await openWindow()).queryByText("mio.p12")).toBeNull();
  });

  it("signs in a waiting field, with an optional timestamp", async () => {
    const dialog = await openWindow();
    enable(dialog);
    await chooseCertificate(dialog);
    fireEvent.change(dialog.getByLabelText("Dónde firmar"), { target: { value: "Cliente" } });
    expect(dialog.queryByText("Colocar en la página")).toBeNull();
    fireEvent.change(dialog.getByLabelText(/TSA/), { target: { value: "http://tsa.example.com" } });
    dialog.getByText(/la conexión no va cifrada/);
    fireEvent.click(signNow(dialog));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().signature).toMatchObject({ field_name: "Cliente", tsa_url: "http://tsa.example.com" });
    expect(sent().signature!.box).toBeUndefined();
  });

  it("places the text stamp on the page and keeps what was typed", async () => {
    const dialog = await openWindow();
    enable(dialog);
    await chooseCertificate(dialog);
    fireEvent.click(dialog.getByText("Colocar en la página"));
    expect(screen.queryByRole("dialog")).toBeNull();
    const overlay = view.container.querySelector(".pdf-page-workspace .editor-overlay")!;
    // jsdom reports an empty page box, so the origin is the centre of the page.
    fireEvent.pointerDown(overlay, { button: 0, clientX: 0, clientY: 0 });
    fireEvent.pointerMove(overlay, { clientX: 95, clientY: 47.5 });
    fireEvent.pointerUp(overlay, { clientX: 95, clientY: 47.5 });
    const back = dialogNow("Firmas");
    back.getByText("Irá en el lugar que marcaste en la página 1.");
    expect(back.getByLabelText<HTMLInputElement>("Contraseña").value).toBe("cl4ve");
    expect(view.container.querySelector(".signature-area")).not.toBeNull();
    fireEvent.click(signNow(back));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    const box = sent().signature!.box as Record<string, number>;
    expect([box.x, box.y, box.width, box.height].map(Math.round)).toEqual([150, 200, 100, 50]);
    expect(sent().manifest.objects).toEqual([]);
  });

  it("uses the drawn signature as the stamp", async () => {
    const dialog = await openWindow();
    enable(dialog);
    await chooseCertificate(dialog);
    fireEvent.click(dialog.getByLabelText("Mi firma dibujada"));
    expect(signNow(dialog).disabled).toBe(true);
    fireEvent.click(dialog.getByText("Elegir una imagen de mi firma", { selector: "fieldset button" }));
    await waitFor(() => expect(view.container.querySelector(".editor-object")).not.toBeNull());
    expect(view.container.textContent).toContain("Mueve tu firma a su lugar");
    const again = await openWindow();
    again.getByText("El dibujo de la página 1 será el sello.");
    fireEvent.click(signNow(again));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    const drawing = sent().manifest.objects.find((item) => item.type === "signature_visual")!;
    expect(sent().signature).toMatchObject({ stamp_object_id: drawing.id, visible: true });
    expect(sent().signature).not.toHaveProperty("box");
  });

  it("adds a drawing alone without any digital signature", async () => {
    const dialog = await openWindow();
    fireEvent.click(dialog.getByText("Elegir una imagen de mi firma"));
    await waitFor(() => expect(view.container.querySelector(".editor-object")).not.toBeNull());
    const exporting = await openExport();
    exporting.getByText("La copia no llevará una firma digital nueva.");
    fireEvent.click(exporting.getByText("Exportar PDF"));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().signature).toBeUndefined();
  });

  it("does not offer to sign a document certified without changes", async () => {
    mocks.check = { ...kept, can_sign: false, can_add_stamp: false };
    const dialog = await openWindow();
    dialog.getByText(/no admite ningún cambio/);
    expect(dialog.getByRole<HTMLInputElement>("checkbox", { name: /Firmar con mi certificado/ }).disabled).toBe(true);
  });

  it("asks for a signature without a stamp when the certification requires it", async () => {
    mocks.check = { ...kept, can_add_stamp: false };
    const dialog = await openWindow();
    enable(dialog);
    await chooseCertificate(dialog);
    expect(signNow(dialog).disabled).toBe(true);
    fireEvent.click(dialog.getByLabelText("Nada, firmar sin sello"));
    fireEvent.click(signNow(dialog));
    await waitFor(() => expect(mocks.startExport).toHaveBeenCalled());
    expect(sent().signature).toMatchObject({ visible: false });
  });
});
