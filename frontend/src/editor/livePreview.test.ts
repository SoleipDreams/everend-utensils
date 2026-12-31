// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BridgeResponse } from "../types";
import { liveView, PreviewLoader, previewRequest, type PreviewRequest } from "./livePreview";
import { paragraphObject } from "./textEdits";
import type { PdfEditorDocument, PdfPageDescriptor } from "./types";

const block = (text: string, y: number, paragraph: number) => ({ text, bounds: { x: 20, y, width: 50, height: 11 }, origin: [20, y + 10] as [number, number], font: "Arial", font_xref: 3, size: 10, color: 0, flags: 0, paragraph_id: paragraph });
const page: PdfPageDescriptor = { id: "a", kind: "source", source_index: 0, width: 300, height: 400, rotation: 90, crop: { x: 0, y: 0, width: 100, height: 100 }, text_blocks: [block("Uno", 40, 1), block("Dos", 80, 2)] };
const original: PdfEditorDocument = { pages: [page], objects: [], document_operations: {} };
const paragraph = (number: number, text?: string) => { const item = paragraphObject(page, [page.text_blocks![number - 1]], 1, number); return text === undefined ? item : { ...item, id: `p${number}`, payload: { ...item.payload, text } }; };
const request = (key: string, scale = 1): PreviewRequest => ({ key, scale, pageId: "a", states: new Map(), pages: [page], objects: [] });
const answer = (extra = {}): BridgeResponse => ({ id: "x", type: "result", ok: true, preview: { page_id: "a", mime: "image/png", data: "AA==", width: 1, height: 1, objects: [], warnings: [], warning_details: [], ...extra } } as unknown as BridgeResponse);

describe("what is asked for", () => {
  it("is nothing while the page is as it was, even with a paragraph open", () => {
    expect(previewRequest(page, [paragraph(1)], original, 1, "true")).toBeNull();
  });

  it("only has the changes of the page, without its turn and its crop", () => {
    const { pages, objects } = previewRequest(page, [paragraph(1), paragraph(2, "Tres")], original, 1, "true")!;
    expect(objects.map((item) => item.id)).toEqual(["p2"]);
    expect(pages).toEqual([{ id: "a", kind: "source", source_index: 0, width: 300, height: 400, rotation: 0 }]);
  });

  it("leaves the place of the paragraph with the caret empty", () => {
    const item = paragraph(1, "Cuatro");
    const typing = previewRequest(page, [item], original, 1, "true", "p1")!;
    expect(typing.objects[0].payload).toMatchObject({ text: "", runs: [] });
    // What is typed later does not change that picture.
    expect(previewRequest(page, [{ ...item, payload: { ...item.payload, text: "Cuatro y" } }], original, 1, "true", "p1")!.key).toBe(typing.key);
  });

  it("includes an image that changes everywhere from another page", () => {
    const image = { ...paragraph(1), id: "i", page_id: "b", type: "edit_image" as const, payload: { action: "delete", scope: "all", original_bounds: paragraph(1).bounds } };
    const { pages, objects, states } = previewRequest(page, [], original, 1, "true", undefined, [{ item: { ...image, id: "i@a-x", page_id: "a" }, source: image, page: { ...page, id: "b" } }])!;
    expect([pages.map((item) => item.id), objects.map((item) => item.id)]).toEqual([["a", "b"], ["i"]]);
    // The copy of the page is what the picture shows.
    expect([...states.keys()]).toEqual(["i@a-x"]);
  });
});

describe("loading pictures", () => {
  const replies: Array<(value: BridgeResponse) => void> = [];
  const asked: string[] = [];
  let loader: PreviewLoader;
  const settle = async (value: BridgeResponse) => { replies.shift()!(value); await vi.advanceTimersByTimeAsync(0); };
  beforeEach(() => {
    vi.useFakeTimers();
    replies.length = asked.length = 0;
    loader = new PreviewLoader((wanted) => { asked.push(wanted.key); return new Promise((resolve) => { replies.push(resolve); }); }, () => {});
  });
  afterEach(() => vi.useRealTimers());

  it("waits for a pause and only asks for the last one", async () => {
    loader.want([request("1")], 400);
    await vi.advanceTimersByTimeAsync(300);
    loader.want([request("2")], 400);
    await vi.advanceTimersByTimeAsync(399);
    expect(asked).toEqual([]);
    await vi.advanceTimersByTimeAsync(1);
    expect(asked).toEqual(["2"]);
  });

  it("drops an answer that is no longer wanted and asks for the present one", async () => {
    loader.want([request("1")], 0);
    await vi.advanceTimersByTimeAsync(0);
    loader.want([request("2")], 100);
    await vi.advanceTimersByTimeAsync(150);
    expect(asked).toEqual(["1"]);
    await settle(answer());
    expect(loader.get("1")).toBeNull();
    expect(asked).toEqual(["1", "2"]);
    await settle(answer());
    expect(loader.get("2")).not.toBeNull();
  });

  it("uses again a picture that it has, unless it is too small", async () => {
    loader.want([request("1")], 0);
    await vi.advanceTimersByTimeAsync(0);
    await settle(answer());
    loader.want([request("1")], 0);
    await vi.advanceTimersByTimeAsync(10);
    expect(asked).toEqual(["1"]);
    loader.want([request("1", 2)], 0);
    await vi.advanceTimersByTimeAsync(10);
    expect(asked).toEqual(["1", "1"]);
  });

  it("does not keep all the pictures", async () => {
    for (let number = 0; number < 20; number += 1) {
      loader.want([request(String(number))], 0);
      await vi.advanceTimersByTimeAsync(0);
      await settle(answer());
    }
    expect(loader.get("0")).toBeNull();
    expect(loader.get("19")).not.toBeNull();
  });

  it("tries again after a newer request took its place in the engine", async () => {
    loader.want([request("1")], 0);
    await vi.advanceTimersByTimeAsync(0);
    await settle({ id: "x", type: "error", ok: false, code: "superseded" } as unknown as BridgeResponse);
    await vi.advanceTimersByTimeAsync(260);
    expect(asked).toEqual(["1", "1"]);
  });

  it("does not insist on a page that fails, but goes on with the others", async () => {
    loader.want([request("1"), request("2")], 0);
    await vi.advanceTimersByTimeAsync(0);
    await settle({ id: "x", type: "error", ok: false, reason: "La fuente no tiene esas letras" } as unknown as BridgeResponse);
    await vi.advanceTimersByTimeAsync(0);
    expect(asked).toEqual(["1", "2"]);
    expect(loader.unavailable).toBe(false);
  });

  it.each([["the command is unknown", { id: "x", type: "error", ok: false, reason: "Comando desconocido: preview_pdf_page" }], ["the answer has no picture", { id: "x", type: "result", ok: true }]])("stops asking when %s", async (_name, reply) => {
    loader.want([request("1")], 0);
    await vi.advanceTimersByTimeAsync(0);
    await settle(reply as unknown as BridgeResponse);
    loader.want([request("2")], 0);
    await vi.advanceTimersByTimeAsync(500);
    expect(asked).toEqual(["1"]);
  });
});

it("knows which objects the picture shows as they are and which are out of date", () => {
  const [still, changed, unseen] = [paragraph(1, "Uno y"), paragraph(2, "Dos y"), { ...paragraph(1, "x"), id: "new" }];
  const drawn = { x: 1, y: 2, width: 3, height: 4 };
  const picture = { key: "k", scale: 1, image: null as never, warnings: [], states: new Map([still, changed].map((item) => [item.id, JSON.stringify(item)])), drawn: new Map([["p2", drawn]]) };
  const objects = [still, { ...changed, z_index: 9 }, unseen];
  const view = liveView(picture, objects, {}, null);
  expect([[...view.settled], [...view.replaced], [...view.outdated]]).toEqual([["p1"], ["p1", "p2"], [["p2", drawn]]]);
  expect([...liveView(picture, objects, { p1: drawn }, null).settled]).toEqual([]);
  expect([...liveView(picture, objects, {}, "p1").settled]).toEqual([]);
});
