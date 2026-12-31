// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { cleanParameters } from "../../batch/logic";
import { languageOptions } from "../../i18n";
import { renameCopy } from "./copy";
import RenamePanel, { type RenamePlan } from "./RenamePanel";

const bridge = vi.hoisted(() => ({ emit: (_payload: unknown) => {}, requestPlan: vi.fn(), requestBridge: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: unknown) => void) => { bridge.emit = (payload) => handler({ payload }); return () => {}; } }));
vi.mock("../../bridge", () => ({ createRequestId: () => `plan-${bridge.requestPlan.mock.calls.length + 1}`, requestPlan: bridge.requestPlan, cancelOperation: vi.fn(async () => ({})), requestBridge: bridge.requestBridge }));

const files = ["C:/d/a.pdf", "C:/d/b.pdf"];
const plan: RenamePlan = { name_pattern: "{fecha} {tipo}", items: [
  { path: files[0], original: "a.pdf", name: "2024-03-05 Factura", folder: "2024", keep: false, error: null, source: "ocr", notes: [], facts: { type: { value: "Factura", confidence: "high" }, date: { value: "2024-03-05", confidence: "medium" } } },
  { path: files[1], original: "b.pdf", name: "b", folder: "Sin fecha", keep: true, error: null, source: "text", notes: [{ code: "ambiguous_date", message: "" }, { code: "not_enough", message: "" }], facts: { date: { value: "2024-04-03", confidence: "low" } } },
] };
const onReady = vi.fn();
let current: Record<string, unknown> = {};

function Host() {
  const [parameters, setParameters] = useState<Record<string, unknown>>({});
  current = parameters;
  return <RenamePanel files={files} parameters={parameters} language="es" onParameters={(changes) => setParameters((all) => ({ ...all, ...changes }))} onReady={onReady} />;
}
async function show() {
  render(<Host />);
  await waitFor(() => expect(bridge.requestPlan).toHaveBeenCalledTimes(1));
  await act(async () => bridge.emit({ id: "plan-1", type: "result", ok: true, plan }));
}

beforeEach(() => { bridge.requestPlan.mockReset().mockResolvedValue({ ok: true }); bridge.requestBridge.mockReset().mockResolvedValue({ ok: true, renames: [] }); onReady.mockReset(); });
afterEach(cleanup);

it("copies with the names on screen, which the person can edit or leave out", async () => {
  await show();
  expect(current).toMatchObject({ names: { [files[0]]: "2024/2024-03-05 Factura", [files[1]]: "Sin fecha/b" }, skip: [] });
  expect(onReady).toHaveBeenLastCalledWith(true);
  screen.getByText("seguro"); screen.getByText("dudoso");
  screen.getByText("Leído de un escaneo: revisa las cifras.");
  screen.getByText("La fecha se puede leer de dos maneras y no se usó.");

  fireEvent.change(screen.getByLabelText("Nombre nuevo: a.pdf"), { target: { value: "Sillas/mesas" } });
  fireEvent.click(screen.getByLabelText("Incluir: b.pdf"));
  expect(current).toMatchObject({ names: { [files[0]]: "2024/Sillas-mesas" }, skip: [files[1]] });
  expect(cleanParameters(current, [files[0]])).toMatchObject({ names: { [files[0]]: "2024/Sillas-mesas" }, skip: [] });
  fireEvent.change(screen.getByLabelText("Nombre nuevo: a.pdf"), { target: { value: " " } });
  screen.getByText("Escribe un nombre para cada archivo.");
  expect(onReady).toHaveBeenLastCalledWith(false);
  expect(bridge.requestPlan).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole("button", { name: "número" }));
  await waitFor(() => expect(bridge.requestPlan).toHaveBeenCalledTimes(2));
  expect(bridge.requestPlan.mock.calls[1][3]).toEqual({ name_pattern: "{fecha} {tipo} {numero}", folders: "none" });
});

it("renames the originals only after confirming, and undoes it", async () => {
  const change = (problem: object | null = null) => ({ path: files[0], from: "a.pdf", to: "2024-03-05 Factura.pdf", problem });
  bridge.requestBridge.mockImplementation(async (command: string) => ({
    list_renames: { ok: true, renames: bridge.requestBridge.mock.calls.some(([name]) => name === "rename_files") && !bridge.requestBridge.mock.calls.some(([name]) => name === "undo_rename") ? [{ rename_id: "r1", created_at: "2024-05-01T10:00:00+00:00", count: 1, folder: "C:/d" }] : [] },
    check_renames: { ok: true, items: [change(), { ...change({ code: "same", message: "" }), path: files[1], from: "b.pdf", to: "b.pdf" }] },
    rename_files: { ok: true, rename_id: "r1", renamed: 1, items: [change()] },
    undo_rename: { ok: true, rename_id: null, restored: 1, items: [change()] },
  }[command]));
  await show();
  fireEvent.click(screen.getByRole("button", { name: "Renombrar los originales…" }));
  await screen.findByText("Ya tiene ese nombre");
  expect(bridge.requestBridge.mock.calls.map(([command]) => command)).not.toContain("rename_files");
  fireEvent.click(screen.getByRole("button", { name: "Renombrar los originales (1)" }));
  await screen.findByText("Archivos renombrados: 1");
  expect(bridge.requestBridge).toHaveBeenCalledWith("rename_files", { items: [{ path: files[0], name: "2024-03-05 Factura" }, { path: files[1], name: "b" }] });
  expect(onReady).toHaveBeenLastCalledWith(false);
  fireEvent.click(await screen.findByRole("button", { name: "Deshacer" }));
  await screen.findByText("Nombres recuperados: 1");
  await waitFor(() => expect(onReady).toHaveBeenLastCalledWith(true));
  expect(screen.queryByRole("button", { name: "Deshacer" })).toBeNull();
});

it("has every text in the ten languages", () => {
  const keys = Object.keys(renameCopy("en"));
  for (const { value } of languageOptions) expect(Object.entries(renameCopy(value)).filter(([, text]) => text.trim()).map(([key]) => key), value).toEqual(keys);
});
