// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { languageOptions } from "../../i18n";
import { scanCopy, scanToolTexts } from "./copy";
import { FULL, mergeOrder, moveCorner, type PlannedPhoto, type Point } from "./logic";
import ScanPanel from "./ScanPanel";

const bridge = vi.hoisted(() => ({ handlers: new Set<(event: unknown) => void>(), plan: vi.fn(), cancel: vi.fn(), request: vi.fn(), ids: 0 }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: unknown) => void) => { bridge.handlers.add(handler); return () => bridge.handlers.delete(handler); } }));
vi.mock("../../bridge", () => ({ createRequestId: () => `plan-${++bridge.ids}`, requestPlan: bridge.plan, cancelOperation: bridge.cancel, requestBridge: bridge.request }));

const SHEET: Point[] = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]];
const photo = (file: string, extra: Partial<PlannedPhoto> = {}): PlannedPhoto => ({ file, name: file, corners: SHEET, confidence: 1, found: true, mode: "color", rotation: 0, width: 1200, height: 1600, needs_review: false, after: `data:${file}`, ...extra });
const emit = (payload: object) => act(async () => { for (const handler of [...bridge.handlers]) handler({ payload }); });
const answer = (photos: PlannedPhoto[], text = { wanted: true, available: true, reason: "" }) => emit({ id: bridge.plan.mock.calls.slice(-1)[0]?.[0], type: "result", ok: true, plan: { photos, text } });

const ready = vi.fn();
let sent: Record<string, any> = {};
function Host({ files }: { files: string[] }) {
  const [parameters, setParameters] = useState<Record<string, unknown>>({});
  sent = parameters;
  return <ScanPanel files={files} parameters={parameters} language="es" onReady={ready} onParameters={(changes) => setParameters((current) => ({ ...current, ...changes }))} />;
}

beforeEach(() => {
  bridge.plan.mockReset().mockResolvedValue({ ok: true });
  bridge.cancel.mockReset().mockResolvedValue({ ok: true });
  bridge.request.mockReset().mockResolvedValue({ ok: true, preview: { data_uri: "data:photo", width: 1200, height: 1600 } });
  bridge.handlers.clear(); ready.mockReset(); sent = {};
});
afterEach(cleanup);

async function open(photos: PlannedPhoto[], files = photos.map((entry) => entry.file)) {
  const view = render(<Host files={files} />);
  await waitFor(() => expect(bridge.plan).toHaveBeenCalledTimes(1));
  await answer(photos);
  return view;
}

describe("the scan panel", () => {
  it("analyses the photos by itself and sends what it shows", async () => {
    await open([photo("a.jpg"), photo("b.jpg", { rotation: 180 })]);
    expect(bridge.plan.mock.calls[0].slice(1)).toEqual(["scan_photos", ["a.jpg", "b.jpg"], { recognize_text: true, ocr_language: "auto" }]);
    expect(ready).toHaveBeenLastCalledWith(true);
    expect(sent).toMatchObject({ scan_mode: "auto", page_size: "auto", one_per_photo: false, two_sided: false, recognize_text: true, order: [] });
    expect(sent.photos).toEqual([{ file: "a.jpg", corners: SHEET, rotation: 0, mode: "color" }, { file: "b.jpg", corners: SHEET, rotation: 180, mode: "color" }]);
    expect(JSON.stringify(sent)).not.toContain("data:");
  });

  it("changes the order, turns and leaves out photos without analysing them again", async () => {
    await open([photo("a.jpg"), photo("b.jpg"), photo("c.jpg")]);
    fireEvent.click(screen.getByRole("button", { name: "Poner c.jpg antes" }));
    fireEvent.click(screen.getByRole("button", { name: "Girar a.jpg" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Incluir b.jpg" }));
    expect(sent.order).toEqual(["a.jpg", "c.jpg", "b.jpg"]);
    expect(sent.photos).toEqual([expect.objectContaining({ file: "a.jpg", rotation: 90 }), expect.objectContaining({ file: "c.jpg" }), { file: "b.jpg", exclude: true }]);
    // Only the photo that changed is drawn again.
    await waitFor(() => expect(bridge.plan).toHaveBeenCalledTimes(2), { timeout: 2000 });
    expect(bridge.plan.mock.calls[1][2]).toEqual(["a.jpg"]);
    expect(bridge.plan.mock.calls[1][3]).toMatchObject({ recognize_text: false, photos: [{ file: "a.jpg", rotation: 90 }] });
    await answer([photo("a.jpg", { rotation: 90, after: "data:turned" })]);
    expect(document.querySelector('img[src="data:turned"]')).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: "Incluir a.jpg" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Incluir c.jpg" }));
    expect(ready).toHaveBeenLastCalledWith(false);
  });

  it("points out the doubtful photo and lets its corners be moved with the keyboard and the pointer", async () => {
    await open([photo("a.jpg"), photo("b.jpg", { corners: FULL, found: false, confidence: 0.3, needs_review: true })]);
    screen.getByText(/En 1 foto no se ven bien los bordes/);
    fireEvent.click(screen.getByRole("button", { name: "Ajustar b.jpg" }));
    const editor = await screen.findByRole("region", { name: "Ajustar b.jpg" });
    within(editor).getByText(/se usa la foto completa/);
    const corner = await within(editor).findByRole("button", { name: /Esquina superior izquierda/ });
    fireEvent.keyDown(corner, { key: "ArrowRight", shiftKey: true });
    fireEvent.keyDown(corner, { key: "ArrowDown", shiftKey: true });
    expect(sent.photos[1].corners[0]).toEqual([0.02, 0.02]);
    expect(screen.queryByText(/En 1 foto no se ven bien/)).toBeNull();

    vi.spyOn(corner.parentElement as HTMLElement, "getBoundingClientRect").mockReturnValue({ left: 0, top: 0, width: 300, height: 400 } as DOMRect);
    const pointer = (type: string, x: number, y: number) => fireEvent(corner, Object.assign(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y, button: 0 }), { pointerId: 1 }));
    pointer("pointerdown", 6, 8); pointer("pointermove", 60, 40); pointer("pointerup", 60, 40);
    expect(sent.photos[1].corners[0]).toEqual([0.2, 0.1]);
    fireEvent.click(within(editor).getByRole("button", { name: "Usar la foto completa" }));
    expect(sent.photos[1].corners).toEqual(FULL);
    fireEvent.click(within(editor).getByRole("button", { name: "Deshacer mis cambios" }));
    screen.getByText(/En 1 foto no se ven bien/);
  });

  it("uses one look for all photos or a different one for each", async () => {
    await open([photo("a.jpg"), photo("b.jpg")]);
    fireEvent.change(screen.getByLabelText("Aspecto de todas las fotos"), { target: { value: "photo" } });
    expect(sent.photos[0]).toEqual({ file: "a.jpg", mode: "photo", rotation: 0, corners: FULL });
    fireEvent.click(screen.getByRole("button", { name: "Ajustar a.jpg" }));
    fireEvent.change(screen.getByLabelText("Aspecto"), { target: { value: "bw" } });
    expect(sent.photos.map((entry: { mode: string }) => entry.mode)).toEqual(["bw", "photo"]);
    expect(sent.photos[0].corners).toEqual(SHEET);
  });

  it("keeps the corrections when a photo is added and only analyses the new one", async () => {
    const view = await open([photo("a.jpg"), photo("b.jpg")]);
    fireEvent.click(screen.getByRole("button", { name: "Girar b.jpg" }));
    view.rerender(<Host files={["a.jpg", "b.jpg", "c.jpg"]} />);
    await waitFor(() => expect(bridge.plan.mock.calls.some((call) => call[2].join() === "c.jpg")).toBe(true));
    expect(ready).toHaveBeenLastCalledWith(false);
    const call = bridge.plan.mock.calls.find((entry) => entry[2].join() === "c.jpg");
    await emit({ id: call?.[0], type: "result", ok: true, plan: { photos: [photo("c.jpg")], text: { wanted: true, available: true, reason: "" } } });
    expect(ready).toHaveBeenLastCalledWith(true);
    expect(sent.photos.map((entry: { rotation: number }) => entry.rotation)).toEqual([0, 90, 0]);
  });

  it("explains a photo that cannot be used, and that there is no text recognition", async () => {
    render(<Host files={["a.jpg", "z.heic"]} />);
    await waitFor(() => expect(bridge.plan).toHaveBeenCalled());
    await answer([photo("a.jpg"), { file: "z.heic", name: "z.heic", error: "Expórtala como JPG." } as PlannedPhoto], { wanted: true, available: false, reason: "Sin idiomas." });
    screen.getByText(/HEIC no se pueden abrir aquí/); screen.getByText("No estará en el PDF"); screen.getByText(/sin texto que se pueda buscar/);
    expect(sent.photos[1]).toEqual({ file: "z.heic", exclude: true });
    expect(ready).toHaveBeenLastCalledWith(true);
  });

  it("can be stopped and started again", async () => {
    render(<Host files={["a.jpg"]} />);
    await waitFor(() => expect(bridge.plan).toHaveBeenCalledTimes(1));
    fireEvent.click(await screen.findByRole("button", { name: "Detener" }));
    expect(bridge.cancel).toHaveBeenCalledWith(bridge.plan.mock.calls[0][0]);
    fireEvent.click(await screen.findByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(bridge.plan).toHaveBeenCalledTimes(2));
  });
});

describe("corners and order", () => {
  it("never folds the sheet or leaves the photo", () => {
    expect(moveCorner(SHEET, 0, [0.95, 0.95])).toBe(SHEET);
    expect(moveCorner(SHEET, 0, [-3, 0.2])[0]).toEqual([0, 0.2]);
  });

  it("follows the list of files when it is sorted there", () => {
    expect(mergeOrder(["b", "a"], ["a", "b"])).toEqual(["a", "b"]);
    expect(mergeOrder(["b", "a"], ["a", "b", "c"])).toEqual(["b", "a", "c"]);
    expect(mergeOrder(["b", "a"], ["a"])).toEqual(["a"]);
  });
});

describe.each(languageOptions.map((option) => option.value))("scan texts (%s)", (language) => {
  it("are complete", () => {
    const copy = scanCopy(language);
    expect(Object.keys(copy).sort()).toEqual(Object.keys(scanCopy("en")).sort());
    const texts = [...scanToolTexts[language], ...Object.values(copy.modes), ...copy.corners, ...Object.entries(copy).flatMap(([name, value]) => typeof value === "string" ? [value] : typeof value === "function" ? (name === "review" ? [1, 2, 5].map((count) => copy.review(count)) : [(value as (name: string) => string)("a.jpg")]) : [])];
    for (const text of texts) { expect(text.trim()).not.toBe(""); expect(text).not.toMatch(/undefined|NaN/); }
    if (language !== "en") expect(copy.recognizeHint).not.toBe(scanCopy("en").recognizeHint);
  });
});
