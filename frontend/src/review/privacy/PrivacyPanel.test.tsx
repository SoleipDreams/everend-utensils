// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ plan: vi.fn(), cancel: vi.fn(), bridge: vi.fn(), emit: null as null | ((event: unknown) => void), ids: 0 }));
vi.mock("../../bridge", () => ({ requestPlan: mocks.plan, cancelOperation: mocks.cancel, requestBridge: mocks.bridge, createRequestId: () => `plan-${++mocks.ids}` }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: unknown) => void) => { mocks.emit = handler; return () => {}; } }));
import { languageOptions } from "../../i18n";
import type { BatchItem } from "../../types";
import { privacyCopy } from "./copy";
import { groupFindings, pageList, type Finding, type PrivacyPlan } from "./findings";
import PrivacyPanel from "./PrivacyPanel";
import PrivacyResult from "./PrivacyResult";

const finding = (id: string, changes: Partial<Finding> = {}): Finding => ({ id, group: id, category: "dni", confidence: "sure", page: 1, place: "text", text: "12345678", before: "con DNI ", after: ", vive", areas: [[0.1, 0.2, 0.3, 0.05]], ...changes });
const file = (input: string, findings: Finding[], changes = {}) => ({ input, error: null, findings, scanned_pages: [], unread_pages: [], unread_reason: "", unclear_pages: [], attachments: 0, hidden_layers: false, signatures: 0, missing_words: [], ...changes });
const sample: PrivacyPlan = { files: [
  file("C:/x/uno.pdf", [
    finding("a1", { group: "g0" }), finding("a2", { group: "g0", page: 3 }),
    finding("a3", { group: "g1", text: "87654321" }),
    finding("a4", { group: "g2", category: "address", confidence: "possible", text: "Av. Inventada 123" }),
  ]),
  file("C:/x/dos.pdf", [finding("b1", { category: "unread", confidence: "possible", place: "picture", text: "", before: "", after: "" })], { unread_pages: [1, 2, 3, 7], unread_reason: "unavailable" }),
] };

const onParameters = vi.fn();
const onReady = vi.fn();
const show = (files = ["C:/x/uno.pdf", "C:/x/dos.pdf"]) => render(<PrivacyPanel files={files} parameters={{}} language="es" onParameters={onParameters} onReady={onReady} />);
const answer = (payload: object) => act(async () => { mocks.emit?.({ payload: { id: `plan-${mocks.ids}`, ...payload } }); });
const sent = () => onParameters.mock.lastCall?.[0];

beforeEach(() => {
  [mocks.plan, mocks.cancel, mocks.bridge, onParameters, onReady].forEach((mock) => mock.mockReset());
  mocks.plan.mockResolvedValue({ ok: true });
  mocks.cancel.mockResolvedValue({ ok: true });
  mocks.bridge.mockResolvedValue({ ok: true, preview: { mime: "image/png", data: "AAAA", width: 10, height: 10 } });
});
afterEach(cleanup);

describe("choosing what to hide", () => {
  it("searches on its own and ticks only what is sure", async () => {
    show();
    await screen.findByText("Buscando datos personales…");
    expect(mocks.plan.mock.calls[0].slice(1)).toEqual(["redact_personal_data", ["C:/x/uno.pdf", "C:/x/dos.pdf"], { private_words: [] }]);
    expect(onReady).toHaveBeenLastCalledWith(false);
    await answer({ type: "result", ok: true, plan: sample });
    screen.getByText("Datos por ocultar: 2 · Lugares: 3");
    expect(sent()).toEqual({ confirm: ["a1", "a2", "a3"], private_words: [], same_value: false });
    expect(onReady).toHaveBeenLastCalledWith(true);
    expect(mocks.plan).toHaveBeenCalledTimes(1);
    screen.getByText("Los archivos sin nada marcado no generan una copia.");
  });

  it("ticks a category, a value or a single place", async () => {
    show();
    await answer({ type: "result", ok: true, plan: sample });
    const all = screen.getByRole<HTMLInputElement>("checkbox", { name: "Marcar todo: DNI (Perú)" });
    expect(all.checked).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "12345678 · Página 3" }));
    expect(sent().confirm).toEqual(["a1", "a3"]);
    expect(all.indeterminate).toBe(true);
    fireEvent.click(all);
    expect(sent().confirm).toEqual(["a1", "a2", "a3"]);
    fireEvent.click(all);
    expect(sent().confirm).toEqual([]);
    expect(onReady).toHaveBeenLastCalledWith(false);
    screen.getByText("Marca al menos un dato para continuar.");
    fireEvent.click(screen.getByRole("checkbox", { name: /Av\. Inventada 123/ }));
    expect(sent().confirm).toEqual(["a4"]);
  });

  it("says what could not be read", async () => {
    show();
    await answer({ type: "result", ok: true, plan: sample });
    const second = within(screen.getByRole("region", { name: "dos.pdf" }));
    second.getByText(/no se leyeron: 1-3, 7\. Pueden contener datos personales\. Este equipo no puede leer/);
    second.getByText("Zona sin leer");
    expect(second.queryByText(/No se encontraron datos/)).toBeNull();
  });

  it("does not promise that an empty result is clean and shows the files that failed", async () => {
    show();
    await answer({ type: "result", ok: true, plan: { files: [file("C:/x/uno.pdf", []), { input: "C:/x/dos.pdf", error: "PDF dañado", findings: [] }] } });
    screen.getByText(/Eso no garantiza que no los haya/);
    screen.getByText(/PDF dañado/);
    expect(onReady).toHaveBeenLastCalledWith(false);
  });

  it("searches again with new words and keeps the choices", async () => {
    show();
    await answer({ type: "result", ok: true, plan: sample });
    fireEvent.click(screen.getByRole("checkbox", { name: /^87654321/ }));
    fireEvent.change(screen.getByLabelText("También quiero ocultar"), { target: { value: " Ana Inventada ; Otra" } });
    fireEvent.click(screen.getByRole("button", { name: "Añadir" }));
    await waitFor(() => expect(mocks.plan).toHaveBeenCalledTimes(2));
    expect(mocks.plan.mock.calls[1][3]).toEqual({ private_words: ["Ana Inventada", "Otra"] });
    expect(onReady).toHaveBeenLastCalledWith(false);
    const files = sample.files.map((entry) => ({ ...entry, missing_words: [1] }));
    await answer({ type: "result", ok: true, plan: { files } });
    expect(sent()).toEqual({ confirm: ["a1", "a2"], private_words: ["Ana Inventada", "Otra"], same_value: false });
    expect(screen.getAllByText(/no aparece/)).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Quitar Otra" }));
    await waitFor(() => expect(mocks.plan.mock.lastCall?.[3]).toEqual({ private_words: ["Ana Inventada"] }));
  });

  it("shows the page with a mark on each finding", async () => {
    show();
    await answer({ type: "result", ok: true, plan: sample });
    await screen.findByRole("img", { name: "Página 1" });
    expect(mocks.bridge).toHaveBeenLastCalledWith("preview_pdf_page", expect.objectContaining({ input_file: "C:/x/uno.pdf", page_id: "source-0" }));
    expect(document.querySelectorAll(".privacy-mark")).toHaveLength(3);
    expect(document.querySelectorAll(".privacy-mark.is-chosen")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /^Página 3/ }));
    await screen.findByRole("img", { name: "Página 3" });
    expect(document.querySelector<HTMLElement>(".privacy-mark.is-focused")?.style.left).toBe("10%");
    mocks.bridge.mockResolvedValue({ ok: false });
    fireEvent.click(screen.getByRole("button", { name: /Zona sin leer/ }));
    await screen.findByText("No se pudo mostrar la página.");
  });

  it("can be cancelled and started again", async () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(mocks.cancel).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Buscar datos personales" }));
    expect(mocks.plan).toHaveBeenCalledTimes(2);
    await answer({ type: "error", reason: "Algo falló" });
    screen.getByRole("alert");
  });
});

describe("after hiding", () => {
  const item = (privacy: object): BatchItem => ({ input: "C:/x/uno.pdf", status: "completed", output_files: [], privacy } as unknown as BatchItem);

  it("asks the person to check the copy and says what is still visible", () => {
    render(<PrivacyResult items={[item({ hidden: 4, left: 2, unread_pages: [2] })]} language="es" />);
    screen.getByText(/Abre la copia y revísala antes de compartirla/);
    screen.getByText("Lugares ocultados: 4");
    screen.getByText(/sigue visible en otros lugares que no marcaste: 2/);
    screen.getByText(/no se leyeron: 2/);
  });

  it("does not speak of a copy when there is none", () => {
    render(<PrivacyResult items={[item({ hidden: 0 })]} language="es" />);
    screen.getByText(/no se creó una copia/);
    expect(screen.queryByText(/Abre la copia/)).toBeNull();
  });
});

describe("texts and lists", () => {
  it("has every text, with its values, in every language", () => {
    const base = privacyCopy("en");
    const holes = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
    for (const { value: code } of languageOptions) for (const key of Object.keys(base) as Array<keyof typeof base>) {
      expect(privacyCopy(code)[key], `${code}.${key}`).toBeTruthy();
      expect(holes(privacyCopy(code)[key]), `${code}.${key}`).toEqual(holes(base[key]));
    }
  });

  it("groups by value and shortens page lists", () => {
    expect(groupFindings(sample.files[0].findings).map(({ category, values }) => [category, values.map((value) => value.items.length)])).toEqual([["dni", [2, 1]], ["address", [1]]]);
    expect(pageList([1, 2, 3, 7])).toBe("1-3, 7");
  });
});
