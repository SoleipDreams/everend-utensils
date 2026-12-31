// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { languageOptions } from "../../i18n";
import { seriesCopy } from "./copy";
import SeriesPanel, { type SeriesPlan } from "./SeriesPanel";
import SeriesResult from "./SeriesResult";

const bridge = vi.hoisted(() => ({ emit: (_payload: unknown) => {}, requestPlan: vi.fn(), open: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: unknown) => void) => { bridge.emit = (payload) => handler({ payload }); return () => {}; } }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: bridge.open }));
vi.mock("../../bridge", () => ({ createRequestId: () => `plan-${bridge.requestPlan.mock.calls.length + 1}`, requestPlan: bridge.requestPlan, cancelOperation: vi.fn(async () => ({})) }));

const mark = (name: string, extra: object) => ({ name, kind: "mark" as const, pages: [1], column: null, status: "matched" as const, quoted: false, ...extra });
const plan: SeriesPlan = {
  ready: false, marks: [mark("nombre", { column: "Nombre" }), mark("cargo", { status: "missing" }), mark("curso", { status: "unchanged", quoted: true })], missing: ["cargo"],
  columns: ["Nombre", "Puesto"], unused_columns: ["Puesto"], sheets: ["Uno", "Dos"], sheet: "Uno", documents: 2, row_numbers: [2, 4], empty_cells: [{ row: 4, column: "Nombre" }], empty_count: 1,
  name_pattern: "{plantilla} {Nombre}", notes: [{ code: "signed", message: "" }], names: [{ row: 2, name: "carta Ana.pdf" }, { row: 4, name: "carta 4.pdf" }],
};
const onReady = vi.fn();
let current: Record<string, unknown> = {};

function Host({ files = ["carta.pdf"] }: { files?: string[] }) {
  const [parameters, setParameters] = useState<Record<string, unknown>>({});
  current = parameters;
  return <SeriesPanel files={files} parameters={parameters} language="es" onParameters={(changes) => setParameters((all) => ({ ...all, ...changes }))} onReady={onReady} />;
}
const answer = async (calls: number, value: SeriesPlan) => {
  await waitFor(() => expect(bridge.requestPlan).toHaveBeenCalledTimes(calls));
  await act(async () => bridge.emit({ id: `plan-${calls}`, type: "result", ok: true, plan: value }));
};

beforeEach(() => { bridge.requestPlan.mockReset().mockResolvedValue({ ok: true }); bridge.open.mockReset().mockResolvedValue("C:/datos/lista.xlsx"); onReady.mockReset(); });
afterEach(cleanup);

it("asks for the table, lets the person decide what is missing and shows the result of a row", async () => {
  const { rerender } = render(<Host />);
  expect(bridge.requestPlan).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Elegir tabla" }));
  await screen.findByText("lista.xlsx");
  await answer(1, plan);
  screen.getByText("Elige qué va en: cargo");
  screen.getByText("Celdas vacías, que quedarán en blanco: Nombre (fila 4)");
  screen.getByText("Puede ser una cita normal");
  screen.getByText(/La plantilla está firmada/);
  expect(onReady).not.toHaveBeenCalledWith(true);

  fireEvent.change(screen.getByLabelText("Columna de la tabla: cargo"), { target: { value: "Puesto" } });
  expect(current.matching).toEqual({ cargo: "Puesto" });
  const preview = { row: 2, pictures: [{ page: 1, width: 10, height: 10, data_uri: "data:image/png;base64,AA" }], warnings: [{ code: "text_shrunk", message: "" }] };
  await answer(2, { ...plan, ready: true, missing: [], preview });
  expect(bridge.requestPlan.mock.calls[1][3]).toMatchObject({ table: "C:/datos/lista.xlsx", matching: { cargo: "Puesto" } });
  await waitFor(() => expect(onReady).toHaveBeenLastCalledWith(true));
  screen.getByText("carta Ana.pdf");
  screen.getByText("El texto no cabía y se hizo más pequeño");
  screen.getByAltText("Así quedará. Página 1");

  fireEvent.click(screen.getByRole("button", { name: "Fila siguiente" }));
  await waitFor(() => expect(bridge.requestPlan).toHaveBeenCalledTimes(3));
  expect(bridge.requestPlan.mock.calls[2][3]).toMatchObject({ preview_row: 4 });
  expect(current).not.toHaveProperty("preview_row");

  fireEvent.change(screen.getByLabelText("Hoja"), { target: { value: "Dos" } });
  expect(current).toMatchObject({ sheet: "Dos", matching: undefined });
  rerender(<Host files={["otra.pdf"]} />);
  expect(screen.queryByText("Qué va en cada lugar")).toBeNull();
});

it("leaves a mark blank or unchanged and adds pieces to the name", async () => {
  render(<Host />);
  fireEvent.click(screen.getByRole("button", { name: "Elegir tabla" }));
  await answer(1, plan);
  const [blank, keep] = [...screen.getByLabelText<HTMLSelectElement>("Columna de la tabla: cargo").options].slice(-2);
  fireEvent.change(screen.getByLabelText("Columna de la tabla: cargo"), { target: { value: blank.value } });
  fireEvent.change(screen.getByLabelText("Columna de la tabla: nombre"), { target: { value: keep.value } });
  expect(current.matching).toEqual({ cargo: "", nombre: null });
  fireEvent.click(screen.getByRole("button", { name: "fila" }));
  expect(current.name_pattern).toBe("{plantilla} {Nombre} {fila}");
  await waitFor(() => expect(bridge.requestPlan).toHaveBeenCalledTimes(2));
  await act(async () => bridge.emit({ id: "plan-2", type: "error", ok: false, reason: "La tabla está dañada." }));
  expect(screen.getByRole("alert").textContent).toBe("La tabla está dañada.");
  expect(onReady).not.toHaveBeenCalledWith(true);
});

it("reports the rows to check without their contents", () => {
  render(<SeriesResult language="es" details={{ notices: [{ code: "font_substituted", rows: [3] }, { code: "letters_substituted", rows: [2, 3] }, { code: "empty", rows: [5] }], items: [{ row: 2, status: "completed" }, { row: 7, status: "failed", code: "no_fit" }] }} />);
  screen.getByText("fila 7: Un texto no cabe ni con letra más pequeña");
  screen.getByText("Revisa las letras: algunas necesitaron otra fuente: fila 2, 3");
  screen.getByText("Celdas vacías, que quedarán en blanco: fila 5");
});

it("has every text in the ten languages", () => {
  const keys = Object.keys(seriesCopy("en"));
  for (const { value } of languageOptions) expect(Object.entries(seriesCopy(value)).filter(([, text]) => text.trim()).map(([key]) => key), value).toEqual(keys);
});
