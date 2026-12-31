import { useEffect, useMemo, useReducer, useRef } from "react";
import { requestBridge } from "../bridge";
import type { BridgeResponse } from "../types";
import { isChanged } from "./changes";
import { exportedObjects } from "./imageEdits";
import { shownWarnings, type ExportWarning } from "./ExportWarnings";
import type { DocumentEditManifestV1, PdfBounds, PdfEditorDocument, PdfEditorObject, PdfInspection, PdfPageDescriptor } from "./types";

/** A page as the export would leave it. */
export type PagePicture = {
  key: string;
  /** Pixels per point that were asked for. The engine may give fewer on a very large page. */
  scale: number;
  image: HTMLImageElement;
  /** How each changed object was when the picture was taken, to know which ones it still shows. */
  states: ReadonlyMap<string, string>;
  /** Where the engine really drew them. */
  drawn: ReadonlyMap<string, PdfBounds>;
  warnings: ExportWarning[];
};
/** A change of an image that is repeated in this page, with the change that it comes from and its page. */
export type Repeated = { item: PdfEditorObject; source: PdfEditorObject; page: PdfPageDescriptor };
/** What to ask for. The same key always gives the same picture. */
export type PreviewRequest = { key: string; scale: number; pageId: string; states: ReadonlyMap<string, string>; pages: PdfPageDescriptor[]; objects: PdfEditorObject[] };
export type PageLive = { picture: PagePicture | null; warnings: ReadonlyMap<string, ExportWarning[]> };

const TYPING_PAUSE = 400;
/** Moving a slider or holding an arrow key also makes many changes in a row. */
const PAUSE = 120;
const RETRY = 250;
/** Pictures in memory take four bytes per pixel, so this is about 200 MB. */
const MAX_PIXELS = 50_000_000;
const MAX_PICTURES = 16;
const MIN_SCALE = 0.5;
const MAX_SCALE = 4;

const REMOVED = "removed";
/** Objects are never modified, only replaced, so each one is described once. */
const known = new WeakMap<PdfEditorObject, string>();
function stateOf(item: PdfEditorObject) {
  let state = known.get(item);
  if (state === undefined) { state = JSON.stringify(item); known.set(item, state); }
  return state;
}

/** The paragraph with the caret is typed over the page, so that picture leaves its place empty. */
function withoutText(item: PdfEditorObject): PdfEditorObject { return { ...item, bounds: (item.payload.original_bounds as PdfBounds[] | undefined)?.[0] || item.bounds, style: {}, payload: { ...item.payload, text: "", runs: [], original_text: undefined, original_align: undefined } }; }

/** The editor turns the page, frames its crop and writes headers and page numbers by itself. */
function bare({ text_blocks: _text, image_blocks: _images, annotations: _annotations, crop: _crop, ...page }: PdfPageDescriptor): PdfPageDescriptor { return { ...page, rotation: 0 }; }

/** Null when the page is still as in the original, which is already on screen. */
export function previewRequest(page: PdfPageDescriptor, objects: PdfEditorObject[], original: PdfEditorDocument, scale: number, options: string, typing?: string, repeated: Repeated[] = []): PreviewRequest | null {
  const changed = objects.filter((item) => isChanged(item, original));
  if (!changed.length && !repeated.length) return null;
  const elsewhere = repeated.filter(({ source }) => source.page_id !== page.id);
  const pages = [page, ...new Set(elsewhere.map((entry) => entry.page))].map(bare);
  const states = new Map([...changed.map((item) => [item.id, item.id === typing ? REMOVED : stateOf(item)] as const), ...repeated.map(({ item }) => [item.id, stateOf(item)] as const)]);
  const sent = exportedObjects([...changed.map((item) => item.id === typing ? withoutText(item) : item), ...new Set(elsewhere.map(({ source }) => source))]);
  return { key: [JSON.stringify(pages), options, ...sent.map(stateOf)].join("\n"), scale, pageId: page.id, states, pages, objects: sent };
}

type Ask = (request: PreviewRequest) => Promise<BridgeResponse>;

async function readPicture(request: PreviewRequest, response: BridgeResponse): Promise<PagePicture | null> {
  const preview = response.preview as unknown as { mime?: string; data?: string; objects?: Array<{ id: string; bounds?: PdfBounds | null }>; warning_details?: ExportWarning[] } | undefined;
  if (!preview || typeof preview.data !== "string") return null;
  const image = new Image();
  image.src = `data:${preview.mime || "image/png"};base64,${preview.data}`;
  // Ready to be painted, so that it replaces what is on screen without a blank moment.
  await image.decode?.();
  return {
    key: request.key, scale: request.scale, image, states: request.states, warnings: shownWarnings(preview.warning_details),
    drawn: new Map((preview.objects || []).flatMap((item) => item.bounds && request.states.get(item.id) !== REMOVED ? [[item.id, item.bounds] as const] : [])),
  };
}

/** Asks for one picture at a time, always the one that matters most now, and keeps the last ones. */
export class PreviewLoader {
  private wanted: PreviewRequest[] = [];
  private pictures = new Map<string, PagePicture>();
  private failed = new Set<string>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private busy = false;
  private stopped = false;
  /** Older engines do not have the command. */
  unavailable = false;

  constructor(private ask: Ask, private changed: () => void) {}

  get(key: string | undefined): PagePicture | null {
    const picture = key === undefined ? undefined : this.pictures.get(key);
    if (!picture) return null;
    this.pictures.delete(picture.key);
    this.pictures.set(picture.key, picture);
    return picture;
  }

  /** Replaces what was wanted before. The pause starts again, so that it waits until the typing stops. */
  want(requests: PreviewRequest[], pause: number) {
    this.wanted = requests;
    this.wait(pause);
  }

  private wait(pause: number) {
    clearTimeout(this.timer);
    this.timer = this.next() ? setTimeout(() => { this.timer = undefined; void this.load(); }, pause) : undefined;
  }

  stop() { this.stopped = true; clearTimeout(this.timer); this.wanted = []; }
  restart() { this.stopped = false; }

  private next() {
    if (this.unavailable || this.stopped) return undefined;
    return this.wanted.find(({ key, scale }) => !this.failed.has(key) && !((this.pictures.get(key)?.scale ?? 0) >= scale * 0.95));
  }

  private async load() {
    const request = this.next();
    if (!request || this.busy) return;
    this.busy = true;
    let pause = 0;
    try {
      const response = await this.ask(request);
      if (response.ok) {
        const picture = await readPicture(request, response);
        if (!picture) this.unavailable = true;
        // The page may have changed meanwhile, and then its answer is of no use.
        else if (!this.stopped && this.wanted.some(({ key }) => key === request.key)) this.keep(picture);
      } else if (response.code === "superseded") pause = RETRY;
      else if (/desconocido/i.test(String(response.reason))) this.unavailable = true;
      else this.failed.add(request.key);
    } catch { this.failed.add(request.key); }
    this.busy = false;
    if (this.stopped) return;
    this.changed();
    // Someone may be typing, and then the pause that has already begun is respected.
    if (this.timer === undefined) this.wait(pause);
  }

  private keep(picture: PagePicture) {
    this.pictures.delete(picture.key);
    this.pictures.set(picture.key, picture);
    const pixels = ({ image }: PagePicture) => image.naturalWidth * image.naturalHeight;
    let total = [...this.pictures.values()].reduce((sum, item) => sum + pixels(item), 0);
    for (const [key, item] of this.pictures) {
      if (key === picture.key || (this.pictures.size <= MAX_PICTURES && total <= MAX_PIXELS)) break;
      total -= pixels(item);
      this.pictures.delete(key);
    }
  }
}

/** Objects whose drawing has to be seen on the page, on top of an older picture. */
export type LiveView = {
  /** Already in the picture as they are now. */
  settled: ReadonlySet<string>;
  /** Their original is no longer in the picture. */
  replaced: ReadonlySet<string>;
  /** Places where the picture shows something that has moved or changed. */
  outdated: ReadonlyMap<string, PdfBounds>;
};

export function liveView(picture: PagePicture | null, objects: PdfEditorObject[], moving: Record<string, PdfBounds>, typing: string | null): LiveView {
  const view = { settled: new Set<string>(), replaced: new Set<string>(), outdated: new Map<string, PdfBounds>() };
  if (!picture) return view;
  for (const item of objects) {
    const state = picture.states.get(item.id);
    if (state === undefined) continue;
    view.replaced.add(item.id);
    if (state === REMOVED) continue;
    if (item.id !== typing && !moving[item.id] && state === stateOf(item)) view.settled.add(item.id);
    else view.outdated.set(item.id, picture.drawn.get(item.id) || item.bounds);
  }
  return view;
}

/** Real pictures of the pages in view, kept up to date with the document. */
export function useLivePreview({ inspection, document, original, password, allowFontFallback, zoom, visible, repeated, typing, paused }: {
  inspection: PdfInspection | null; document: PdfEditorDocument; original: PdfEditorDocument | null; password: string; allowFontFallback: boolean; zoom: number;
  /** Pages on screen, the most important first. */
  visible: PdfPageDescriptor[];
  /** Images that change because another one does, by page. */
  repeated: ReadonlyMap<string, PdfEditorObject[]>;
  /** Object with the caret. */
  typing: string | null;
  /** During a drag the page only shows what is being dragged. */
  paused: boolean;
}): (pageId: string) => PageLive {
  const [, refresh] = useReducer((count: number) => count + 1, 0);
  const context = useRef({ password, allowFontFallback });
  context.current = { password, allowFontFallback };
  const loader = useMemo(() => inspection && new PreviewLoader((request) => {
    const manifest: DocumentEditManifestV1 = {
      schema_version: 1, source: { path: inspection.path, fingerprint: inspection.fingerprint }, pages: request.pages, objects: request.objects, document_operations: {},
      export_options: { optimize: false, flatten_forms: false, flatten_annotations: false, post_actions: [], allow_font_fallback: context.current.allowFontFallback },
    };
    return requestBridge("preview_pdf_page", { input_file: inspection.path, password: context.current.password, page_id: request.pageId, manifest, scale: request.scale });
  }, refresh), [inspection]);
  useEffect(() => { loader?.restart(); return () => loader?.stop(); }, [loader]);

  const scale = Math.round(Math.max(MIN_SCALE, Math.min(MAX_SCALE, zoom * Math.min(window.devicePixelRatio || 1, 2))) * 100) / 100;
  const pages = visible.map((page) => {
    const copies = (repeated.get(page.id) || []).flatMap((item) => {
      const source = document.objects.find(({ id }) => item.id.startsWith(`${id}@`));
      const other = source && document.pages.find(({ id }) => id === source.page_id);
      return source && other ? [{ item, source, page: other }] : [];
    });
    const objects = document.objects.filter((item) => item.page_id === page.id).sort((left, right) => left.z_index - right.z_index);
    const request = (caret?: string) => original ? previewRequest(page, objects, original, scale, String(allowFontFallback), caret, copies) : null;
    const complete = request();
    const typed = typing && complete?.states.has(typing) && objects.find((item) => item.id === typing)?.type === "edit_text" ? request(typing) : null;
    return { page, objects, complete, shown: typed || complete };
  });
  // The complete picture goes first: it brings the warnings and is ready when the text is accepted.
  const requests = pages.flatMap(({ complete, shown }) => [...new Set([complete, shown])].filter((item): item is PreviewRequest => Boolean(item)));
  const signature = requests.map((request) => `${request.scale}${request.key}`).join("\n");
  useEffect(() => {
    if (paused) loader?.want([], 0);
    else loader?.want(requests, typing || window.document.activeElement?.matches("textarea") ? TYPING_PAUSE : PAUSE);
  // The signature says when something else has to be asked for.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loader, signature, paused]);

  const last = useRef(new Map<string, PagePicture>());
  const warned = useRef(new Map<string, ExportWarning[]>());
  for (const id of last.current.keys()) if (!pages.some(({ page }) => page.id === id)) { last.current.delete(id); warned.current.delete(id); }
  const live = new Map<string, PageLive>(pages.map(({ page, complete, shown }) => {
    if (!complete || !shown) { last.current.delete(page.id); warned.current.delete(page.id); return [page.id, { picture: null, warnings: new Map() }] as const; }
    const ready = loader?.get(shown.key);
    if (ready) last.current.set(page.id, ready);
    const checked = loader?.get(complete.key);
    if (checked) warned.current.set(page.id, checked.warnings);
    let picture = last.current.get(page.id) || null;
    // It shows a change that was taken back, and the original below it is not known here.
    if (picture && [...picture.states.keys()].some((id) => !complete.states.has(id))) picture = null;
    const warnings = new Map<string, ExportWarning[]>();
    for (const warning of warned.current.get(page.id) || []) if (warning.object_id && complete.states.has(warning.object_id)) warnings.set(warning.object_id, [...(warnings.get(warning.object_id) || []), warning]);
    return [page.id, { picture, warnings }] as const;
  }));
  return (pageId) => live.get(pageId) || NOTHING;
}

const NOTHING: PageLive = { picture: null, warnings: new Map() };
