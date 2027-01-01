import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open, save } from "@tauri-apps/plugin-dialog";
import {
  AlignCenter, AlignLeft, AlignRight, ArrowDown, ArrowLeft, ArrowUp, BoxSelect, CheckCircle2, Copy, Crop,
  File, FileImage, FileOutput, FilePlus2, FileSignature, FolderOpen, FormInput, GitCompare, Highlighter, Image, Link, ListPlus,
  Lock, Maximize, MessageSquare, MousePointer2, MoveHorizontal, Pencil, Redo2, RotateCw, Rows2, Save, Search, Square, Stamp,
  ScanText, Strikethrough, TextCursorInput, Trash2, Type, Underline, Undo2, Unlock, X, ZoomIn, ZoomOut,
} from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { authorizePdfPath, cancelOperation, createRequestId, openFile, openPath, readPdfBytes, requestBridge, startEditorExport } from "../bridge";
import type { BridgeEvent } from "../types";
import type { Language } from "../i18n";
import { FindBar } from "./FindBar";
import { FormatBar } from "./FormatBar";
import { ChangeList } from "./ChangeList";
import { listChanges, type Change } from "./changes";
import { useLivePreview } from "./livePreview";
import { sameLook, textChanges } from "./textFormat";
import { ReviewList } from "./ReviewList";
import { ExportWarnings, shownWarnings, type ExportWarning } from "./ExportWarnings";
import { knownDrawings, loadDrawings } from "./drawings";
import { boundsChanges, DRAG_THRESHOLD, nextTarget, resizeBounds, restoreRatio, targetsAt } from "./gestures";
import { withBounds, withPending, type PendingEdit } from "./pendingEdit";
import { watchFontFailures, type EditingExit } from "./RichTextEditor";
import { DocumentPanel, ObjectProperties } from "./Panels";
import { ImageTools } from "./ImageTools";
import { exportedObjects, isImage, repeatedChanges, replacedBy, turnImage, withFit } from "./imageEdits";
import { fileName, IMAGE_FILTERS, originalImage, useImageTools } from "./useImageTools";
import { SignatureWindow } from "./SignatureWindow";
import { FRONT_ANNOTATIONS, MARK_TOOLS, isMovable, PageSurface, paragraphRegions, type Corner, type SurfaceActions, type ToolId } from "./PageSurface";
import { AnnotationPanel, BookmarkPanel, SidebarTabs, ThumbnailList, type SidebarTab } from "./Sidebar";
import { NO_PROTECTION, protectionError, ProtectionSettings, toEncryption } from "./ProtectionSettings";
import { checkSignatures, NO_SIGNING, signingError, SigningSummary, stampObject, toSignature, useSignatureCheck, type Signing } from "./SigningSettings";
import { signatureCopy } from "../signatures/copy";
import { describeSignature } from "../signatures/SignatureList";
import { localizeSigningError } from "../signatures/signingCopy";
import { currentBookmarks } from "./bookmarks";
import { layoutPages, pageAt, type PageLayout } from "./pageLayout";
import { loadImportedPdf, releaseSources } from "./sources";
import { copyFor } from "./labels";
import { RecoveredNotice, type Recovered } from "./RecoveredNotice";
import { localDraftKey, refreshDraftInspection, saveLocalPdfDraft } from "./drafts";
import { boundsFromPoints, displaySize, intersects, sameBounds, screenToPageDelta, screenToPagePoint, unionBounds, type Point } from "./geometry";
import { applyMutation, createObject, historyReducer, type EditorMutation } from "./store";
import { findInDocument, findInText, isLockedText, keysAfterReplace, markedLines, matchKey, neighborParagraph, paragraphEdits, replaceMatches, wholeParagraphEdit, type FindOptions, type TextMatch, type TextRun } from "./textEdits";
import type { DocumentEditManifestV1, PdfAnnotation, PdfBounds, PdfDocumentOperations, PdfEditorDocument, PdfEditorObject, PdfEncryption, PdfInspection, PdfObjectType, PdfPageDescriptor } from "./types";
import "./editor.css";
import "./imageSign.css";

type Props = { path: string; language: Language; onClose: () => void; onRecognizeText?: () => void };

/** Without text, and with an image that covers most of the page. */
function isScanned(page: PdfPageDescriptor, mainPath: string): boolean {
  return page.kind === "source" && page.source_path === mainPath && !page.text_blocks?.length
    && Boolean(page.image_blocks?.some(({ bounds }) => bounds.width * bounds.height > page.width * page.height * 0.6));
}
type Drag = { startX: number; startY: number; bounds: Record<string, PdfBounds>; corner?: Corner; rotation?: number; moved?: boolean; latest?: Record<string, PdfBounds>; repeated?: boolean };
/** One stay in a paragraph, from the click to the moment it is accepted or cancelled. */
type TextSession = { id: string; key: string; pageId: string; paragraphId?: number; created: boolean; start: TextRun[]; align?: string; last?: TextRun[] };

const MIN_ZOOM = 0.2;
const MAX_ZOOM = 4;
const VIEW_KEY = "everend-pdf-editor-view";
/** Space around the pages, which is also the padding of the workspace. */
const PAGE_MARGIN = 34;
/** Pages closer than this to the visible area are drawn in advance. */
const OVERSCAN = 500;
const NO_MATCHES: TextMatch[] = [];
const NO_OBJECTS: PdfEditorObject[] = [];
/** These tools stay active, because they are normally used several times in a row. */
const STICKY_TOOLS = new Set<ToolId>(["ink", ...MARK_TOOLS]);
const DEFAULT_SIZES: Partial<Record<ToolId, [number, number]>> = { text: [180, 44], shape: [150, 90], stamp: [170, 44], signature_area: [180, 54], link: [150, 24], form_field: [170, 24] };

/** How a picture looks, apart from its place. */
function copiedPicture({ crop, flip_x, flip_y, fit, keep_proportion }: Record<string, unknown>) { return { crop, flip_x, flip_y, fit, keep_proportion }; }
function clampZoom(value: number) { return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value)); }
function uniqueId(prefix: string) { return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`; }
function initialDocument(inspection: PdfInspection): PdfEditorDocument {
  const fieldType = (value: unknown) => {
    const type = String(value || "").toLowerCase();
    if (type.includes("check")) return "checkbox";
    if (type.includes("radio")) return "radio";
    if (type.includes("combo")) return "combo";
    if (type.includes("list")) return "list";
    if (type.includes("signature")) return "signature";
    return "text";
  };
  const objects: PdfEditorObject[] = inspection.forms.map((field, index) => {
    const page = inspection.pages[Number(field.page_index)];
    return createObject(page.id, "form_field", index + 1, {
      id: `existing-field-${String(field.xref)}`,
      bounds: field.bounds as PdfBounds,
      payload: {
        existing: true,
        xref: field.xref,
        name: field.name,
        field_type: fieldType(field.field_type),
        value: field.value ?? "",
        help: field.help ?? "",
        required: Boolean(field.required),
        read_only: Boolean(field.read_only),
        options: field.options ?? [],
      },
    });
  });
  return {
    pages: inspection.pages.map((page) => ({ ...page, kind: "source", source_path: inspection.path })),
    objects,
    document_operations: { metadata: inspection.metadata },
  };
}

function toManifest(inspection: PdfInspection, document: PdfEditorDocument, options: { optimize: boolean; flattenForms: boolean; flattenAnnotations: boolean; postActions: DocumentEditManifestV1["export_options"]["post_actions"]; allowFontFallback?: boolean; encryption?: PdfEncryption; removeSignatures?: boolean }): DocumentEditManifestV1 {
  return {
    schema_version: 1,
    source: { path: inspection.path, fingerprint: inspection.fingerprint },
    pages: document.pages,
    objects: exportedObjects(document.objects),
    document_operations: document.document_operations,
    export_options: {
      optimize: options.optimize,
      flatten_forms: options.flattenForms,
      flatten_annotations: options.flattenAnnotations,
      post_actions: options.postActions,
      allow_font_fallback: Boolean(options.allowFontFallback),
      ...(options.encryption ? { encryption: options.encryption } : {}),
      ...(options.removeSignatures ? { signatures: "remove" as const } : {}),
    },
  };
}

/** The export dialog scrolls, so its errors would otherwise appear out of sight. */
function revealError(element: HTMLElement | null) { element?.scrollIntoView?.({ block: "nearest" }); }

export default function PDFEditor({ path, language, onClose, onRecognizeText }: Props) {
  const [scanNoticeClosed, setScanNoticeClosed] = useState(false);
  const c = copyFor(language);
  const [pdfDocument, setPdfDocument] = useState<PDFDocumentProxy | null>(null);
  const [inspection, setInspection] = useState<PdfInspection | null>(null);
  const [history, dispatch] = useReducer(historyReducer, { past: [], present: { pages: [], objects: [], document_operations: {} }, future: [] });
  const [activePageId, setActivePageId] = useState("");
  const [selectedPageIds, setSelectedPageIds] = useState<string[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [activeTool, setActiveTool] = useState<ToolId>("select");
  const [shapeKind, setShapeKind] = useState("rectangle");
  const [zoom, setZoom] = useState(0.95);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [passwordNeeded, setPasswordNeeded] = useState(false);
  const [password, setPassword] = useState("");
  const [exportOpen, setExportOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportProgress, setExportProgress] = useState(0);
  const [outputPath, setOutputPath] = useState<string | null>(null);
  const [optimize, setOptimize] = useState(true);
  const [allowFontFallback, setAllowFontFallback] = useState(true);
  const [exportWarnings, setExportWarnings] = useState<ExportWarning[]>([]);
  const [flattenForms, setFlattenForms] = useState(false);
  const [flattenAnnotations, setFlattenAnnotations] = useState(false);
  const [signing, setSigning] = useState(NO_SIGNING);
  /** The signature window is open over the export dialog or on its own. */
  const [signatureOpen, setSignatureOpen] = useState(false);
  const signingBefore = useRef<Signing | null>(null);
  const [weakCertificate, setWeakCertificate] = useState(false);
  const [protection, setProtection] = useState(NO_PROTECTION);
  const [exportedUnprotected, setExportedUnprotected] = useState(false);
  const [postActions, setPostActions] = useState<DocumentEditManifestV1["export_options"]["post_actions"]>([]);
  const [savedSnapshot, setSavedSnapshot] = useState("");
  const [recovered, setRecovered] = useState<Recovered | null>(null);
  const [draftBounds, setDraftBounds] = useState<Record<string, PdfBounds>>({});
  const [draftPoints, setDraftPoints] = useState<Point[]>([]);
  const [drawPageId, setDrawPageId] = useState("");
  const [continuous, setContinuous] = useState(() => { try { return window.localStorage.getItem(VIEW_KEY) !== "single"; } catch { return true; } });
  const [viewport, setViewport] = useState({ top: 0, height: 0 });
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>("pages");
  const [editingTextId, setEditingTextId] = useState<string | null>(null);
  const [pageInput, setPageInput] = useState<string | null>(null);
  const [findKey, setFindKey] = useState(0);
  const [findQuery, setFindQuery] = useState("");
  const [replacement, setReplacement] = useState("");
  const [findIndex, setFindIndex] = useState(0);
  const [findOptions, setFindOptions] = useState<FindOptions>({});
  const [reviewOpen, setReviewOpen] = useState(false);
  const [changesOpen, setChangesOpen] = useState(false);
  const [skippedMatches, setSkippedMatches] = useState<ReadonlySet<string>>(new Set());
  const [pendingEdit, setPendingEdit] = useState<PendingEdit | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [fontNotice, setFontNotice] = useState<string | null>(null);
  const workspaceRef = useRef<HTMLElement>(null);
  const propertiesRef = useRef<HTMLElement>(null);
  const passwordCallback = useRef<((password: string) => void) | null>(null);
  const passwordRef = useRef("");
  const activeExport = useRef<{ id: string; inspection: PdfInspection; document?: PdfEditorDocument; unprotected: boolean } | null>(null);
  /** Page to bring into view once it is laid out. */
  const pendingPage = useRef<string | null>(null);
  const pendingMatch = useRef(false);
  /** Where the last jump ended, so that a short page at the end stays the current one. */
  const jump = useRef<{ id: string; top: number } | null>(null);
  /** Page point in the middle of the view, kept in place when the zoom changes. */
  const anchor = useRef({ index: 0, fraction: 0 });
  const trackScrollRef = useRef(() => {});
  const appliedLayout = useRef<PageLayout | null>(null);
  const dragState = useRef<Drag | null>(null);
  const drawPoints = useRef<Point[]>([]);
  const copiedObject = useRef<PdfEditorObject | null>(null);
  /** After leaving the window, what other programs copied is more recent than the copied object. */
  const leftSinceCopy = useRef(false);
  const editClickPoint = useRef<{ x: number; y: number } | null>(null);
  const editSession = useRef(0);
  const textSession = useRef<TextSession | null>(null);
  const replacing = useRef(false);

  // Selected content that has not been changed is shown, but it is not part of the document yet.
  const pending = pendingEdit && selectedIds.includes(pendingEdit.object.id) ? pendingEdit : null;
  const pendingRef = useRef(pending);
  pendingRef.current = pending;
  const presentRef = useRef(history.present);
  presentRef.current = history.present;
  const document = useMemo(() => pending ? applyMutation(history.present, pending.mutation) : history.present, [history.present, pending]);
  const activePage = document.pages.find((page) => page.id === activePageId) || document.pages[0];
  const activeIndex = document.pages.indexOf(activePage);
  const selectedObject = document.objects.find((item) => item.id === selectedIds[0]);
  const objectsByPage = useMemo(() => {
    const groups = new Map<string, PdfEditorObject[]>();
    for (const item of [...document.objects].sort((left, right) => left.z_index - right.z_index)) {
      const group = groups.get(item.page_id);
      if (group) group.push(item); else groups.set(item.page_id, [item]);
    }
    return groups;
  }, [document.objects]);
  const repeatedByPage = useMemo(() => repeatedChanges(document), [document]);
  const pageObjects = objectsByPage.get(activePage?.id) || NO_OBJECTS;
  const layout = useMemo(() => layoutPages(document.pages, zoom), [document.pages, zoom]);
  const findOpen = findKey > 0;
  const matches = useMemo(() => findOpen ? findInDocument(history.present, findQuery, findOptions) : [], [history.present, findOpen, findQuery, findOptions]);
  const acceptedMatches = useMemo(() => matches.filter((match) => !match.locked && !skippedMatches.has(matchKey(match))), [matches, skippedMatches]);
  const currentMatch = Math.min(findIndex, Math.max(0, matches.length - 1));
  const matchesByPage = useMemo(() => {
    const groups = new Map<string, TextMatch[]>();
    for (const match of matches) {
      const group = groups.get(match.pageId);
      if (group) group.push(match); else groups.set(match.pageId, [match]);
    }
    return groups;
  }, [matches]);
  const stampId = stampObject(signing, document.objects, activePage?.id)?.id;
  // A paragraph that is only selected is not in the history: exporting it would count as a change and invalidate signatures.
  const checkedManifest = useMemo(() => (exportOpen || signatureOpen) && inspection ? toManifest(inspection, history.present, {
    optimize, flattenForms, flattenAnnotations, postActions: [], allowFontFallback,
    // The check only needs to know that there will be a password, not which one.
    encryption: protection.enabled ? toEncryption({ ...NO_PROTECTION, enabled: true, password: "-" }) : undefined,
  }) : null, [exportOpen || signatureOpen, inspection, history.present, optimize, flattenForms, flattenAnnotations, allowFontFallback, protection.enabled]);
  const signatureCheck = useSignatureCheck(inspection, checkedManifest, password, stampId);
  const keepsSourcePassword = Boolean(inspection?.encrypted && signatureCheck.check?.kept.length);
  const outputsBlocked = protection.enabled || keepsSourcePassword;
  const hasExistingSignatures = inspection?.signatures.some((signature) => signature.signed) ?? false;
  const isDirty = useMemo(() => Boolean(inspection) && JSON.stringify(history.present) !== savedSnapshot, [history.present, inspection, savedSnapshot]);
  const drawing = activeTool !== "select" && activeTool !== "edit_text";

  const original = useMemo(() => inspection && initialDocument(inspection), [inspection]);
  const changes = useMemo(() => original && (changesOpen || exportOpen) ? listChanges(history.present, original) : [], [original, changesOpen, exportOpen, history.present]);
  const pagesInView = document.pages.filter((page, index) => page === activePage || (continuous && index >= pageAt(layout, viewport.top - PAGE_MARGIN) && index <= pageAt(layout, viewport.top + (viewport.height || 800) - PAGE_MARGIN)));
  const livePreview = useLivePreview({
    inspection, original, document: history.present, password, allowFontFallback, zoom, repeated: repeatedByPage, typing: editingTextId, paused: Object.keys(draftBounds).length > 0,
    visible: pagesInView.sort((left, right) => Number(right === activePage) - Number(left === activePage)),
  });

  const mutate = (mutation: EditorMutation, coalesce?: string) => {
    const change = withPending(pendingRef.current, mutation);
    if (change !== mutation) { pendingRef.current = null; setPendingEdit(null); }
    if (change) dispatch({ type: "mutate", mutation: change, coalesce });
  };
  /** Go from the recovered changes to the PDF as it is in the file, or back. The saved changes are not deleted. */
  function switchRecovered() {
    if (!recovered || !original) return;
    const shown = recovered.away ? recovered.document : original;
    pendingRef.current = null;
    setPendingEdit(null);
    setEditingTextId(null);
    setSelectedIds([]);
    setSkippedMatches(new Set());
    dispatch({ type: "reset", document: shown });
    setActivePageId(shown.pages[0]?.id || "");
    setSelectedPageIds(shown.pages[0] ? [shown.pages[0].id] : []);
    setSavedSnapshot(JSON.stringify(shown));
    setRecovered({ ...recovered, away: !recovered.away });
  }
  const travel = (type: "undo" | "redo") => { setPendingEdit(null); setSkippedMatches(new Set()); dispatch({ type }); };
  const images = useImageTools({
    document, activePage, selected: selectedObject, zoom, labels: c, busy: !inspection || exportOpen || signatureOpen,
    isPresent: (id) => presentRef.current.objects.some((item) => item.id === id) || pendingRef.current?.object.id === id,
    mutate: (mutation) => mutate(mutation), insert: (object) => insertObject(object), nextLayer: () => nextLayer(), notify: setNotice, onPasteObject: () => pasteObject(),
    select: (page, id) => { activatePage(page.id); setSelectedIds([id]); },
  });
  const mutateAll = (mutations: EditorMutation[]) => { if (mutations.length) mutate({ type: "batch", mutations }); };

  useEffect(() => {
    let disposed = false;
    let loadingTask: ReturnType<typeof import("pdfjs-dist")["getDocument"]> | undefined;
    async function loadDocument() {
      setLoading(true);
      setError(null);
      try {
        const authorized = await authorizePdfPath(path);
        const [pdfjs, bytes] = await Promise.all([import("pdfjs-dist"), readPdfBytes(authorized)]);
        pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
        loadingTask = pdfjs.getDocument({ data: bytes });
        loadingTask.onPassword = (updatePassword: (password: string) => void) => {
          passwordCallback.current = updatePassword;
          setPasswordNeeded(true);
          setLoading(false);
        };
        const pdf = await loadingTask.promise;
        if (disposed) return;
        const response = await requestBridge("inspect_pdf", { input_file: authorized, password: passwordRef.current });
        if (!response.ok || !response.document) throw new Error(String(response.reason || c.wrongPassword));
        const details = response.document as unknown as PdfInspection;
        const initial = initialDocument(details);
        let restored = initial;
        let savedAt = "";
        try {
          const draft = window.localStorage.getItem(localDraftKey(details.path, details.fingerprint));
          if (draft) {
            const parsed = JSON.parse(draft) as { document?: PdfEditorDocument; saved_at?: unknown };
            if (parsed.document && Array.isArray(parsed.document.pages) && Array.isArray(parsed.document.objects)) {
              restored = refreshDraftInspection(parsed.document, initial, details.path);
              savedAt = String(parsed.saved_at ?? "");
            }
          }
        } catch { /* Ignore unavailable or invalid local drafts. */ }
        setPdfDocument(pdf);
        setInspection(details);
        dispatch({ type: "reset", document: restored });
        setActivePageId(restored.pages[0]?.id || "");
        setSelectedPageIds(restored.pages[0] ? [restored.pages[0].id] : []);
        setSavedSnapshot(JSON.stringify(restored));
        setRecovered(JSON.stringify(restored) === JSON.stringify(initial) ? null : { document: restored, savedAt, away: false });
        setPasswordNeeded(false);
      } catch (reason) {
        if (!disposed) setError(reason instanceof Error ? reason.message : c.wrongPassword);
      } finally {
        if (!disposed && !passwordCallback.current) setLoading(false);
      }
    }
    void loadDocument();
    return () => { disposed = true; loadingTask?.destroy(); releaseSources(); };
  // The PDF should only be opened again when its path changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  // Bring the requested page into view, or keep the same point of the page after a zoom.
  useLayoutEffect(() => {
    const workspace = workspaceRef.current;
    if (!continuous) appliedLayout.current = null;
    if (!workspace || !continuous || !document.pages.length) return;
    const requested = pendingPage.current ? document.pages.findIndex((page) => page.id === pendingPage.current) : -1;
    if (requested >= 0) {
      pendingPage.current = null;
      scrollToPage(requested);
    } else if (appliedLayout.current !== layout) {
      const index = Math.min(anchor.current.index, document.pages.length - 1);
      if (jump.current?.id === document.pages[index].id) scrollToPage(index);
      else workspace.scrollTop = PAGE_MARGIN + layout.tops[index] + anchor.current.fraction * layout.heights[index] - workspace.clientHeight / 2;
    }
    appliedLayout.current = layout;
    trackScroll();
  // Only a new layout or a requested page moves the view.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout, continuous, activePageId, pdfDocument, loading]);

  useEffect(() => {
    const workspace = workspaceRef.current;
    if (!workspace || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => trackScrollRef.current());
    observer.observe(workspace);
    return () => observer.disconnect();
  }, [pdfDocument, inspection, loading]);

  useEffect(() => {
    if (sidebarTab === "pages") window.document.getElementById(`thumbnail-${activePageId}`)?.scrollIntoView?.({ block: "nearest" });
  }, [activePageId, sidebarTab]);

  useEffect(() => {
    const workspace = workspaceRef.current;
    if (!workspace) return;
    const handleWheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      if (event.deltaY === 0) return;
      setZoom((value) => clampZoom(value * (event.deltaY < 0 ? 1.1 : 1 / 1.1)));
    };
    workspace.addEventListener("wheel", handleWheel, { passive: false });
    return () => workspace.removeEventListener("wheel", handleWheel);
  }, [pdfDocument, inspection, passwordNeeded, loading]);

  useEffect(() => {
    const closeHandler = (event: BeforeUnloadEvent) => {
      if (!isDirty) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", closeHandler);
    let disposed = false;
    let unlisten: (() => void) | undefined;
    getCurrentWindow().onCloseRequested((event) => {
      if (isDirty && !window.confirm(c.closeUnsaved)) event.preventDefault();
    }).then((cleanup) => { if (disposed) cleanup(); else unlisten = cleanup; });
    return () => { disposed = true; window.removeEventListener("beforeunload", closeHandler); unlisten?.(); };
  }, [c, isDirty]);

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    listen<BridgeEvent>("bridge-event", ({ payload }) => {
      const running = activeExport.current;
      if (!running || payload.id !== running.id) return;
      if (payload.type === "progress") setExportProgress(Number(payload.value || 0));
      if (payload.type === "error") { setExporting(false); setError(payload.reason ? localizeSigningError(payload.reason, language) : c.exportFailed); }
      if (payload.type === "result" && payload.ok) {
        setExporting(false);
        setExportOpen(false);
        setProtection(NO_PROTECTION);
        setSigning(NO_SIGNING);
        // Signed copies that are not rewritten keep the password of the original.
        setExportedUnprotected(running.unprotected && !payload.encrypted);
        setWeakCertificate(Boolean((payload.signature as { warnings?: string[] } | null | undefined)?.warnings?.includes("key_usage")));
        setOutputPath(payload.output_files?.[0] || null);
        setExportWarnings(shownWarnings(payload.warning_details as ExportWarning[] | undefined));
        // Only what was exported counts as saved; the user may have kept editing meanwhile.
        if (running.document) {
          setSavedSnapshot(JSON.stringify(running.document));
          setRecovered(null);
          try { saveLocalPdfDraft(running.inspection.path, running.inspection.fingerprint, running.document); }
          catch { /* A successful PDF export remains successful if local storage is full. */ }
        }
      }
    }).then((cleanup) => { if (disposed) cleanup(); else unlisten = cleanup; });
    return () => { disposed = true; unlisten?.(); };
  }, [c]);

  useEffect(() => watchFontFailures((fonts) => setFontNotice(c.fontFailed.replace("{fonts}", fonts.join(", ")))), [c]);

  // The explanation belongs to what was selected. A missing font stays until it is closed.
  const drawingNotice = useRef(false);
  useEffect(() => { setNotice(drawingNotice.current ? c.drawingMove : null); drawingNotice.current = false; }, [selectedIds]);

  useEffect(() => {
    const onBlur = () => { leftSinceCopy.current = true; };
    window.addEventListener("blur", onBlur);
    return () => window.removeEventListener("blur", onBlur);
  }, []);

  // Search starts at the page being read, not at the beginning of the document.
  useEffect(() => {
    setSkippedMatches(new Set());
    if (!matches.length) return;
    const from = matches.findIndex((match) => document.pages.findIndex((page) => page.id === match.pageId) >= activeIndex);
    showMatch(Math.max(0, from));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [findQuery, findOptions]);

  // The page of the match may still have to be created, so this waits until the mark exists.
  useEffect(() => {
    const mark = pendingMatch.current ? workspaceRef.current?.querySelector(".find-match.current") : null;
    if (!mark) return;
    pendingMatch.current = false;
    jump.current = null;
    mark.scrollIntoView?.({ block: "center", inline: "nearest" });
  });

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!inspection || !activePage || exportOpen || signatureOpen) return;
      const target = event.target as HTMLElement;
      const control = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();
      const run = (action: () => void) => { event.preventDefault(); action(); };
      if (control && key === "s") { run(saveLocalProgress); return; }
      if (control && key === "f") { run(() => setFindKey((value) => value + 1)); return; }
      if (control && (key === "+" || key === "=")) { run(() => setZoom((value) => clampZoom(value * 1.1))); return; }
      if (control && key === "-") { run(() => setZoom((value) => clampZoom(value / 1.1))); return; }
      if (control && key === "0") { run(() => setZoom(1)); return; }
      if (target.matches?.("input, textarea, select") || target.isContentEditable || target.closest?.('[contenteditable="true"]')) return;
      if (control) {
        if (key === "z") run(() => travel(event.shiftKey ? "redo" : "undo"));
        if (key === "y") run(() => travel("redo"));
        if (key === "c" && selectedObject) run(() => copyObject(selectedObject));
        // Otherwise the paste event decides, because only it can see what the clipboard has.
        if (key === "v" && copiedObject.current && !leftSinceCopy.current) run(pasteObject);
        return;
      }
      if (event.altKey) return;
      if (images.crop) {
        if (event.key === "Escape") run(images.cancelCrop);
        else if (event.key === "Enter" && !target.closest?.("button")) run(images.applyCrop);
        return;
      }
      if (event.key === "Delete" && selectedIds.length) { run(() => deleteObjects(selectedIds)); return; }
      if (event.key === "Escape" && dragState.current) { cancelDrag(); return; }
      if (event.key === "Escape" && activeTool === "signature_area") { run(() => { cancelDrawing(); setActiveTool("select"); setSignatureOpen(true); }); return; }
      if (event.key === "Escape") { setActiveTool("select"); setSelectedIds([]); cancelDrawing(); return; }
      if (event.key === "PageDown") { run(() => goToPage(activeIndex + 1)); return; }
      if (event.key === "PageUp") { run(() => goToPage(activeIndex - 1)); return; }
      const step = event.shiftKey ? 10 : 1;
      const arrows: Record<string, Point> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (arrows[event.key] && selectedIds.length) { run(() => nudge(arrows[event.key])); return; }
      const tool = tools.find((item) => item.shortcut?.toLowerCase() === key);
      if (tool && !event.repeat && !event.shiftKey) run(() => chooseTool(tool.id));
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  function saveLocalProgress() {
    if (!inspection) return;
    try {
      setRecovered(null);
      saveLocalPdfDraft(inspection.path, inspection.fingerprint, history.present);
      setSavedSnapshot(JSON.stringify(history.present));
      setError(null);
    } catch {
      setError(c.storageFull);
    }
  }

  const closeEditor = useCallback(() => {
    if (!isDirty || window.confirm(c.leaveUnsaved)) onClose();
  }, [c, isDirty, onClose]);

  function submitPassword() {
    if (!passwordCallback.current) return;
    setLoading(true);
    setPasswordNeeded(false);
    const callback = passwordCallback.current;
    passwordCallback.current = null;
    passwordRef.current = password;
    callback(password);
  }

  function chooseTool(id: ToolId) {
    if (id === "image") { void images.addFromDialog("image"); return; }
    if (id === "signature_visual") { openSignatures(); return; }
    setActiveTool(id);
    if (id !== "select") setSelectedIds([]);
  }

  function pageOf(item: PdfEditorObject) { return document.pages.find((page) => page.id === item.page_id); }

  function nextLayer() { return document.objects.reduce((highest, item) => Math.max(highest, item.z_index), 0) + 1; }

  function insertObject(object: PdfEditorObject) {
    mutate({ type: "add-object", object });
    setSelectedIds([object.id]);
    if (!STICKY_TOOLS.has(activeTool)) setActiveTool("select");
    // New text is typed in the panel, so it receives the focus right away.
    if (object.type === "text") window.setTimeout(() => propertiesRef.current?.querySelector("textarea")?.select());
  }

  async function restoreProportions(object: PdfEditorObject) {
    const path = typeof object.payload.path === "string" ? object.payload.path : "";
    const file = path ? await images.readable(path) : null;
    if (path && !file) return;
    const turned = Boolean(file && (document.pages.find((item) => item.id === object.page_id)?.rotation || 0) % 180);
    const size = file ? (turned ? { width: file.height, height: file.width } : file) : object.payload.original_bounds as PdfBounds | undefined;
    const page = document.pages.find((item) => item.id === object.page_id);
    if (!size || !page) return;
    const bounds = restoreRatio(object.bounds, size.width / size.height, page);
    if (sameBounds(bounds, object.bounds) && (!path || object.payload.keep_proportion !== false)) return;
    mutate({ type: "update-object", id: object.id, changes: { bounds, ...(path ? { payload: withFit(object.payload, "fit") } : {}) } });
  }

  function copyObject(object: PdfEditorObject) {
    const blocked = object.type === "edit_annotation" ? c.copyAnnotationBlocked : object.type === "edit_image" && object.payload.action !== "replace" ? c.copyImageBlocked : null;
    copiedObject.current = blocked ? null : object;
    leftSinceCopy.current = false;
    setNotice(blocked);
  }

  function pasteObject() {
    const source = copiedObject.current;
    if (!source || source.type === "edit_annotation") return;
    const base = { ...source, id: crypto.randomUUID(), page_id: activePage.id, bounds: { ...source.bounds, x: source.bounds.x + 12, y: source.bounds.y + 12 }, z_index: nextLayer(), locked: false };
    // Edits of original content refer to one place in one page, so a copy becomes a new object.
    if (source.type === "edit_text") insertObject({ ...base, type: "text", payload: { text: source.payload.text } });
    else if (source.type === "edit_image") { if (source.payload.action === "replace") insertObject({ ...base, type: "image", style: { ...base.style, opacity: Number(source.payload.opacity ?? 1) }, payload: { ...replacedBy(source, String(source.payload.path)).payload, ...copiedPicture(source.payload) } }); }
    else if (source.type === "form_field") insertObject({ ...base, payload: { ...source.payload, existing: false, xref: undefined, name: uniqueId("field") } });
    else insertObject(base);
  }

  function deleteObjects(ids: string[]) {
    const mutations: EditorMutation[] = [];
    for (const item of document.objects.filter((object) => ids.includes(object.id) && !object.locked)) {
      if (item.type === "edit_text") {
        const run = (item.payload.original_runs as TextRun[] | undefined)?.[0];
        mutations.push({ type: "update-object", id: item.id, changes: { payload: { ...item.payload, text: "", runs: run ? [{ ...run, text: "" }] : [] } } });
      } else if (item.type === "edit_image") {
        mutations.push({ type: "update-object", id: item.id, changes: { bounds: item.payload.original_bounds as PdfBounds, payload: { ...item.payload, action: "delete" } } });
      } else if (item.type === "edit_annotation") {
        mutations.push({ type: "update-object", id: item.id, changes: { payload: { ...item.payload, action: "delete" } } });
      } else if (!(item.type === "form_field" && item.payload.existing)) {
        mutations.push({ type: "remove-objects", ids: [item.id] });
      }
    }
    mutateAll(mutations);
    setEditingTextId(null);
    setSelectedIds([]);
  }

  /** Working on a page makes it the current one without moving the view. */
  function activatePage(id: string) {
    if (id === activePage.id) return;
    setActivePageId(id);
    setSelectedPageIds([id]);
  }

  function handlePagePointerDown(event: ReactPointerEvent<HTMLDivElement>, page: PdfPageDescriptor) {
    if (event.button !== 0) return;
    activatePage(page.id);
    if (!drawing) { if (event.target === event.currentTarget) { setSelectedIds([]); images.pressedEmpty(page.id, screenToPagePoint(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect(), page, zoom)); } return; }
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setDrawPageId(page.id);
    drawPoints.current = [screenToPagePoint(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect(), page, zoom)];
    setDraftPoints(drawPoints.current);
  }

  function handlePagePointerMove(event: ReactPointerEvent<HTMLDivElement>, page: PdfPageDescriptor) {
    if (!drawPoints.current.length || page.id !== drawPageId) return;
    const point = screenToPagePoint(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect(), page, zoom);
    drawPoints.current = activeTool === "ink" ? [...drawPoints.current, point] : [drawPoints.current[0], point];
    setDraftPoints(drawPoints.current);
  }

  function cancelDrawing() { drawPoints.current = []; setDraftPoints([]); }

  function handlePagePointerUp(page: PdfPageDescriptor) {
    const points = drawPoints.current;
    if (!points.length || page.id !== drawPageId) return;
    cancelDrawing();
    const start = points[0];
    const end = points[points.length - 1];
    const layer = nextLayer();
    if (activeTool === "ink") {
      if (points.length < 2) return;
      const bounds = boundsFromPoints(points);
      insertObject(createObject(page.id, "ink", layer, { bounds, payload: { points, original_bounds: bounds } }));
      return;
    }
    const dragged = Math.hypot(end[0] - start[0], end[1] - start[1]) >= 4;
    const area = boundsFromPoints([start, end]);
    if (activeTool === "crop") {
      if (area.width < 20 || area.height < 20) return;
      mutate({ type: "update-page", id: page.id, changes: { crop: area } });
      setActiveTool("select");
      return;
    }
    if (MARK_TOOLS.has(activeTool)) { addMark(page, area, dragged); return; }
    const [across, down] = DEFAULT_SIZES[activeTool] || [150, 90];
    // The stamp of a signature is read upright, so on a turned page its box is the other way round.
    const [width, height] = activeTool === "signature_area" && page.rotation % 180 ? [down, across] : [across, down];
    let bounds: PdfBounds = dragged ? area : { x: Math.min(start[0], Math.max(0, page.width - width)), y: Math.min(start[1], Math.max(0, page.height - height)), width, height };
    if (activeTool === "signature_area") {
      // The whole stamp has to be inside what the page shows.
      const shown = page.crop || { x: 0, y: 0, width: page.width, height: page.height };
      const size = { width: Math.min(shown.width, Math.max(40, bounds.width)), height: Math.min(shown.height, Math.max(20, bounds.height)) };
      const x = Math.max(shown.x, Math.min(shown.x + shown.width - size.width, bounds.x));
      const y = Math.max(shown.y, Math.min(shown.y + shown.height - size.height, bounds.y));
      setSigning((current) => ({ ...current, stamp: "text", area: { pageId: page.id, bounds: { x, y, ...size } } }));
      setActiveTool("select");
      setSignatureOpen(true);
      return;
    }
    if (activeTool === "note") bounds = { x: start[0], y: start[1], width: 20, height: 20 };
    if (activeTool === "text") bounds = { ...bounds, width: Math.max(30, bounds.width), height: Math.max(20, bounds.height) };
    if (activeTool === "form_field" || activeTool === "stamp") bounds = { ...bounds, width: Math.max(12, bounds.width), height: Math.max(12, bounds.height) };
    const object = createObject(page.id, activeTool as PdfObjectType, layer, { bounds });
    if (activeTool === "text") object.payload = { text: c.newText };
    if (activeTool === "note") object.payload = { text: c.noteText };
    if (activeTool === "link") object.payload = { url: "https://" };
    if (activeTool === "form_field") object.payload = { field_type: "text", name: uniqueId("field"), value: "" };
    if (activeTool === "stamp") { object.payload = { text: c.stampText, border: true }; object.style = { ...object.style, color: "#c62828", font_size: 20, font_name: "hebo", align: "center" }; }
    if (activeTool === "shape") object.payload = { shape: shapeKind, flip_x: dragged && end[0] < start[0], flip_y: dragged && end[1] < start[1] };
    insertObject(object);
  }

  /** A drag marks the lines it crosses and a click marks the whole paragraph. */
  function addMark(page: PdfPageDescriptor, area: PdfBounds, dragged: boolean) {
    const type = activeTool as PdfObjectType;
    const paragraph = dragged ? undefined : paragraphRegions(page).find((region) => intersects(region.bounds, area));
    if (!dragged && !paragraph) return;
    let bounds = paragraph?.bounds || area;
    let payload: Record<string, unknown> = {};
    if (type !== "redaction") {
      const rects = markedLines(page, bounds);
      // Scanned pages have no text, so the dragged box is marked as it is.
      if (rects.length) {
        bounds = unionBounds(rects);
        payload = { rects, original_bounds: bounds };
      }
    }
    const color = type === "redaction" ? "#000000" : type === "highlight" ? "#ffd400" : "#d32f2f";
    insertObject(createObject(page.id, type, nextLayer(), { bounds, payload, style: { color, fill: color, opacity: type === "highlight" ? 0.45 : 1 } }));
  }

  /** Show original content as selected. It enters the document with its first change. */
  function openPending(edit: PendingEdit) {
    finishEditing();
    setPendingEdit(edit);
    setSelectedIds([edit.object.id]);
    if (!STICKY_TOOLS.has(activeTool)) setActiveTool("select");
  }

  function startEditing(object: PdfEditorObject, point: { x: number; y: number } | null, created = false) {
    if (textSession.current && textSession.current.id !== object.id) finishEditing();
    editClickPoint.current = point;
    editSession.current += 1;
    const text = String(object.payload.text || "");
    textSession.current = {
      id: object.id, key: `typing:${editSession.current}`, pageId: object.page_id, paragraphId: object.payload.paragraph_id as number | undefined, created, align: object.style.align,
      start: (object.payload.runs as TextRun[] | undefined) || [{ text, size: object.style.font_size, font: object.style.font_name }],
    };
    setSelectedIds([object.id]);
    setEditingTextId(object.id);
  }

  /** Without an exit the text is accepted because the user went on with something else. */
  function finishEditing(exit?: EditingExit | "keep") {
    const session = textSession.current;
    if (!session) return;
    textSession.current = null;
    setEditingTextId((current) => current === session.id ? null : current);
    const align = presentRef.current.objects.find((item) => item.id === session.id)?.style.align;
    // Text that ends as it was leaves nothing to undo.
    if (exit === "cancel" || (exit !== "keep" && align === session.align && sameLook(session.last || session.start, session.start))) {
      dispatch({ type: "rollback", coalesce: session.key });
      if (session.created) setSelectedIds((current) => current.filter((id) => id !== session.id));
    }
    if (!exit || exit === "keep") return;
    if (exit === "next" || exit === "previous") {
      const neighbor = session.paragraphId === undefined ? undefined : neighborParagraph(document, session.pageId, session.paragraphId, exit === "next" ? 1 : -1);
      if (neighbor) { chooseParagraph(neighbor.page, neighbor.id, null); return; }
    }
    // The keyboard goes on from the paragraph instead of the beginning of the window.
    workspaceRef.current?.querySelectorAll<HTMLElement>(".text-hit-area").forEach((area) => {
      if (area.dataset.page === session.pageId && area.dataset.paragraph === String(session.paragraphId)) area.focus({ preventScroll: true });
    });
  }

  function changeText(object: PdfEditorObject, text: string, runs: TextRun[]) {
    const session = textSession.current;
    if (!session || session.id !== object.id) return;
    if (!session.last && sameLook(runs, session.start)) return;
    session.last = runs;
    mutate({ type: "update-object", id: object.id, changes: textChanges(object, text, runs) }, session.key);
  }

  function goToChange(change: Change) {
    if (!change.pageId) return;
    finishEditing();
    setExportOpen(false);
    showPage(change.pageId);
    if (change.object) setSelectedIds([change.object.id]);
  }

  function revertChange(change: Change) {
    finishEditing();
    setPendingEdit(null);
    if (change.object) setSelectedIds((current) => current.filter((id) => id !== change.object!.id));
    mutate(change.revert);
  }

  function chooseParagraph(page: PdfPageDescriptor, id: number, point: { x: number; y: number } | null, editing = true) {
    activatePage(page.id);
    const existing = paragraphEdits(document.objects, page.id, id).whole;
    if (existing && !editing) { setSelectedIds([existing.id]); return; }
    if (existing) { startEditing(existing, point); return; }
    if (isLockedText(page, id)) { setNotice(c.textLocked); return; }
    const edit = wholeParagraphEdit(history.present, page, id, nextLayer(), drawingsOf(page));
    openPending(edit);
    if (!drawingsOf(page) && pdfDocument) void loadPageDrawings(page).then((drawings) => {
      const { bounds } = wholeParagraphEdit(history.present, page, id, 0, drawings).object;
      setPendingEdit((current) => current?.object.id === edit.object.id ? withBounds(current, bounds) : current);
    });
    if (editing) startEditing(edit.object, point, true);
  }

  function loadPageDrawings(page: PdfPageDescriptor) {
    const source = page.source_path || path;
    return loadDrawings(source, page.source_index || 0, !inspection || source === inspection.path ? pdfDocument! : loadImportedPdf(source));
  }

  function drawingsOf(page: PdfPageDescriptor) {
    return page.kind === "source" && page.source_index !== undefined ? knownDrawings(page.source_path || path, page.source_index) : [];
  }

  function chooseImage(page: PdfPageDescriptor, imageId: string, bounds: PdfBounds, event?: ReactPointerEvent<HTMLElement>) {
    activatePage(page.id);
    const existing = objectsByPage.get(page.id)?.find((item) => item.type === "edit_image" && item.payload.image_id === imageId);
    if (existing) { setSelectedIds([existing.id]); return; }
    const object = originalImage(page, imageId, bounds, nextLayer());
    openPending({ object, mutation: { type: "add-object", object } });
    if (!event) return;
    images.pressed(object, event.clientX, event.clientY);
    if (!isMovable(object, page)) return;
    // The same gesture that selects the image can already move it.
    event.currentTarget.setPointerCapture?.(event.pointerId);
    dragState.current = { startX: event.clientX, startY: event.clientY, bounds: { [object.id]: bounds } };
  }

  function chooseAnnotation(page: PdfPageDescriptor, annotation: PdfAnnotation, event?: ReactMouseEvent<HTMLElement>) {
    activatePage(page.id);
    finishEditing();
    const existing = objectsByPage.get(page.id)?.find((item) => item.type === "edit_annotation" && item.payload.xref === annotation.xref);
    if (existing && event && event.detail > 0 && selectedIds[0] === existing.id) { cycleSelection(event, page); return; }
    if (existing) { setSelectedIds([existing.id]); return; }
    const object = createObject(page.id, "edit_annotation", nextLayer(), { bounds: annotation.bounds, style: {}, payload: { xref: annotation.xref, annotation_type: annotation.type, action: "update", original: annotation } });
    openPending({ object, mutation: { type: "add-object", object } });
  }

  /** Go on to the next object below the pointer. After the last one it starts again at the front. */
  function cycleSelection(event: ReactMouseEvent<HTMLElement>, page: PdfPageDescriptor) {
    const overlay = event.currentTarget.closest(".editor-overlay");
    if (!overlay) return;
    const point = screenToPagePoint(event.clientX, event.clientY, overlay.getBoundingClientRect(), page, zoom);
    const target = nextTarget(targetsAt(page, objectsByPage.get(page.id) || NO_OBJECTS, point, FRONT_ANNOTATIONS), selectedIds[0]);
    if (!target) return;
    finishEditing();
    activatePage(page.id);
    if (target.object) setSelectedIds([target.object.id]);
    else if (target.kind === "paragraph") chooseParagraph(page, Number(target.id), null, false);
    else if (target.kind === "image") chooseImage(page, target.id, target.bounds);
    else if (target.annotation) chooseAnnotation(page, target.annotation);
  }

  function startDrag(event: ReactPointerEvent<HTMLElement>, object: PdfEditorObject) {
    if (event.button !== 0 || drawing) return;
    event.stopPropagation();
    if (images.crop) return;
    images.pressed(object, event.clientX, event.clientY);
    const repeated = !event.shiftKey && !event.ctrlKey && selectedIds.length === 1 && selectedIds[0] === object.id && editingTextId !== object.id;
    finishEditing(textSession.current?.id === object.id ? "keep" : undefined);
    activatePage(object.page_id);
    const additive = event.shiftKey || event.ctrlKey;
    const selection = additive
      ? (selectedIds.includes(object.id) ? selectedIds.filter((id) => id !== object.id) : [...selectedIds, object.id])
      : (selectedIds.includes(object.id) ? selectedIds : [object.id]);
    setSelectedIds(selection);
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const movable = document.objects.filter((item) => selection.includes(item.id) && isMovable(item, pageOf(item)));
    dragState.current = { startX: event.clientX, startY: event.clientY, bounds: Object.fromEntries(movable.map((item) => [item.id, item.bounds])), repeated };
  }

  function startResize(event: ReactPointerEvent<HTMLElement>, object: PdfEditorObject, corner: Corner) {
    if (event.button !== 0 || object.locked) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    finishEditing("keep");
    setSelectedIds([object.id]);
    dragState.current = { startX: event.clientX, startY: event.clientY, bounds: { [object.id]: object.bounds }, corner, rotation: object.rotation };
  }

  function dragObject(event: ReactPointerEvent<HTMLElement>, page: PdfPageDescriptor) {
    const drag = dragState.current;
    if (!drag || (!drag.moved && Math.hypot(event.clientX - drag.startX, event.clientY - drag.startY) < DRAG_THRESHOLD)) return;
    drag.moved = true;
    const [dx, dy] = screenToPageDelta(event.clientX - drag.startX, event.clientY - drag.startY, page.rotation, zoom);
    drag.latest = Object.fromEntries(Object.entries(drag.bounds).map(([id, bounds]) => [id, drag.corner
      ? resizeBounds(bounds, drag.corner, dx, dy, event.shiftKey, drag.rotation)
      : { ...bounds, x: bounds.x + dx, y: bounds.y + dy }]));
    setDraftBounds(drag.latest);
  }

  function cancelDrag() { dragState.current = null; setDraftBounds({}); }

  function finishDrag(event: ReactPointerEvent<HTMLElement>, page: PdfPageDescriptor) {
    const drag = dragState.current;
    if (!drag) return;
    cancelDrag();
    if (!drag.moved) { if (drag.repeated) cycleSelection(event, page); return; }
    const changes = Object.fromEntries(document.objects.filter((item) => drag.latest?.[item.id]).map((item) => [item.id, boundsChanges(item, drag.latest![item.id])]));
    if (Object.keys(changes).length) mutate({ type: "update-objects", changes });
  }

  function nudge([dx, dy]: Point) {
    const [x, y] = screenToPageDelta(dx, dy, activePage.rotation, 1);
    const movable = document.objects.filter((item) => selectedIds.includes(item.id) && isMovable(item, pageOf(item)));
    if (movable.length) mutate({ type: "update-objects", changes: Object.fromEntries(movable.map((item) => [item.id, { bounds: { ...item.bounds, x: item.bounds.x + x, y: item.bounds.y + y } }])) }, `nudge:${selectedIds.join()}`);
  }

  function updateSelected(changes: Partial<PdfEditorObject>, field?: string, key?: string) {
    if (!selectedObject) return;
    images.cancelCrop();
    const page = pageOf(selectedObject);
    if (changes.bounds && page && isImage(selectedObject) && !selectedObject.locked && !isMovable(selectedObject, page)) return;
    // Turning an image that is cropped moves its cut sides to other sides of the page.
    const complete = changes.rotation !== undefined && !changes.payload && page && isImage(selectedObject) ? turnImage(selectedObject, page, { rotation: changes.rotation }) : changes;
    mutate({ type: "update-object", id: selectedObject.id, changes: complete }, field ? `${selectedObject.id}:${field}` : key);
  }

  function updateOperations(changes: PdfDocumentOperations, field: string) {
    mutate({ type: "document-operations", changes }, `document:${field}`);
  }

  function alignSelection(mode: "left" | "center" | "right") {
    const objects = pageObjects.filter((item) => selectedIds.includes(item.id) && isMovable(item, pageOf(item)));
    if (objects.length < 2) return;
    const box = unionBounds(objects.map((item) => item.bounds));
    mutate({ type: "update-objects", changes: Object.fromEntries(objects.map((item) => [item.id, { bounds: {
      ...item.bounds,
      x: mode === "left" ? box.x : mode === "right" ? box.x + box.width - item.bounds.width : box.x + (box.width - item.bounds.width) / 2,
    } }])) });
  }

  function moveSelectionLayer(direction: -1 | 1) {
    const changes = Object.fromEntries(document.objects.filter((item) => selectedIds.includes(item.id)).map((item) => [item.id, { z_index: Math.max(0, item.z_index + direction) }]));
    if (Object.keys(changes).length) mutate({ type: "update-objects", changes });
  }

  function scrollToPage(index: number) {
    const workspace = workspaceRef.current;
    if (!workspace) return;
    workspace.scrollTop = PAGE_MARGIN + layout.tops[index] - 12;
    jump.current = { id: document.pages[index].id, top: workspace.scrollTop };
  }

  /** Update the visible pages and the current page after a scroll. */
  function trackScroll() {
    const workspace = workspaceRef.current;
    if (!workspace || !continuous || !document.pages.length) return;
    const { scrollTop, clientHeight } = workspace;
    // Rounded, so that small movements do not draw the whole editor again.
    const top = Math.floor(scrollTop / 100) * 100;
    setViewport((current) => current.top === top && current.height === clientHeight ? current : { top, height: clientHeight });
    const middle = scrollTop + clientHeight / 2 - PAGE_MARGIN;
    const index = pageAt(layout, middle);
    anchor.current = { index, fraction: Math.max(0, Math.min(1, (middle - layout.tops[index]) / layout.heights[index])) };
    if (jump.current && Math.abs(jump.current.top - scrollTop) < 2) return;
    jump.current = null;
    const page = document.pages[pageAt(layout, scrollTop + clientHeight * 0.4 - PAGE_MARGIN)];
    if (page.id === activePage.id) return;
    setActivePageId(page.id);
    // Several selected pages are a choice of the user, so reading on does not undo it.
    setSelectedPageIds((current) => current.length > 1 ? current : [page.id]);
  }
  trackScrollRef.current = trackScroll;

  function changeView(next: boolean) {
    pendingPage.current = next ? activePage.id : null;
    setContinuous(next);
    try { window.localStorage.setItem(VIEW_KEY, next ? "continuous" : "single"); } catch { /* The view is only a preference. */ }
  }

  function showPage(id: string) {
    if (id !== activePage.id) {
      pendingPage.current = continuous ? id : null;
      if (!continuous) workspaceRef.current?.scrollTo?.({ top: 0 });
    } else if (continuous) scrollToPage(activeIndex);
    setActivePageId(id);
    setSelectedPageIds([id]);
    setSelectedIds([]);
    setEditingTextId(null);
  }

  function goToPage(index: number) {
    const page = document.pages[Math.max(0, Math.min(document.pages.length - 1, index))];
    if (page) showPage(page.id);
  }

  function fitZoom(mode: "width" | "page") {
    const workspace = workspaceRef.current;
    if (!workspace) return;
    const size = displaySize(activePage);
    const width = (workspace.clientWidth - 72) / size.width;
    setZoom(clampZoom(mode === "width" ? width : Math.min(width, (workspace.clientHeight - 72) / size.height)));
  }

  function showMatch(index: number) {
    if (!matches.length) return;
    const next = (index + matches.length) % matches.length;
    setFindIndex(next);
    pendingMatch.current = true;
    if (matches[next].pageId !== activePage.id) showPage(matches[next].pageId);
  }

  function replaceCurrent() {
    const match = matches[currentMatch];
    if (!match) return;
    if (match.pageId !== activePage.id) { showMatch(currentMatch); return; }
    void applyReplacement([match], false);
    // A replacement that contains the search text is found again, so the search moves past it.
    if (findInText(replacement, findQuery, findOptions).length) setFindIndex((currentMatch + 1) % matches.length);
  }

  async function applyReplacement(found: TextMatch[], all: boolean) {
    const chosen = found.filter((match) => !match.locked);
    if (found.length && !chosen.length) setNotice(c.textLocked);
    if (!chosen.length || replacing.current || !pdfDocument) return;
    finishEditing();
    setPendingEdit(null);
    const before = history.present;
    const unread = document.pages.filter((page) => page.kind === "source" && !drawingsOf(page) && chosen.some((match) => match.pageId === page.id));
    if (unread.length) {
      replacing.current = true;
      await Promise.all(unread.map(loadPageDrawings));
      replacing.current = false;
      // The matches belong to the document as it was, so a change made meanwhile has priority.
      if (presentRef.current !== before) return;
    }
    const mutation = replaceMatches(before, chosen, replacement, drawingsOf);
    mutate(mutation);
    // What is found after replacing everything was skipped or is part of the new text.
    setSkippedMatches(new Set(all
      ? findInDocument(applyMutation(before, mutation), findQuery, findOptions).map(matchKey)
      : keysAfterReplace(matches.filter((item) => skippedMatches.has(matchKey(item)) && !chosen.includes(item)), chosen, replacement.length)));
  }

  function toggleMatches(items: TextMatch[], accept: boolean) {
    setSkippedMatches((current) => {
      const next = new Set(current);
      for (const item of items) if (accept) next.delete(matchKey(item)); else next.add(matchKey(item));
      return next;
    });
  }

  function selectPage(event: ReactMouseEvent, pageId: string) {
    const additive = event.shiftKey || event.ctrlKey || event.metaKey;
    const next = additive
      ? (selectedPageIds.includes(pageId) ? selectedPageIds.filter((id) => id !== pageId) : [...selectedPageIds, pageId])
      : [pageId];
    showPage(pageId);
    setSelectedPageIds(next.length ? next : [pageId]);
  }

  function selectedPages() { return document.pages.filter((page) => selectedPageIds.includes(page.id)); }

  function rotateSelectedPages() {
    mutateAll(selectedPages().flatMap((page): EditorMutation[] => {
      const rotation = (page.rotation + 90) % 360;
      const cropped = history.present.objects.filter((item) => item.page_id === page.id && isImage(item) && item.payload.crop);
      return [{ type: "update-page", id: page.id, changes: { rotation } }, ...cropped.map((item): EditorMutation => ({ type: "update-object", id: item.id, changes: turnImage(item, page, {}, rotation) }))];
    }));
  }

  function duplicateSelectedPages() {
    mutateAll(selectedPages().map((page) => ({ type: "duplicate-page", id: page.id, newId: uniqueId("copy") })));
  }

  function deleteSelectedPages() {
    const ids = selectedPageIds.length ? selectedPageIds : [activePage.id];
    if (ids.length >= document.pages.length) return;
    mutate({ type: "remove-pages", ids });
    const remaining = document.pages.filter((page) => !ids.includes(page.id));
    showPage((remaining.find((page) => document.pages.indexOf(page) > activeIndex) || remaining[remaining.length - 1]).id);
  }

  function addPages(pages: PdfPageDescriptor[]) {
    if (!pages.length) return;
    mutateAll(pages.map((page) => ({ type: "add-page", page })));
    showPage(pages[0].id);
  }

  async function importPdfPages() {
    const selected = await open({ multiple: true, directory: false, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    const pages: PdfPageDescriptor[] = [];
    const failures: string[] = [];
    for (const file of Array.isArray(selected) ? selected : selected ? [selected] : []) {
      try {
        const authorized = await authorizePdfPath(file);
        const response = await requestBridge("inspect_pdf", { input_file: authorized });
        if (!response.ok || !response.document) throw new Error(String(response.reason || "inspect_pdf"));
        pages.push(...(response.document as unknown as PdfInspection).pages.map((page) => ({ ...page, id: uniqueId("imported"), kind: "source" as const, source_path: authorized })));
      } catch (reason) {
        failures.push(`${fileName(file)}: ${reason instanceof Error ? reason.message : String(reason)}`);
      }
    }
    addPages(pages);
    if (failures.length) setError(failures.join(" · "));
  }

  async function addImagePages() {
    const selected = await open({ multiple: true, directory: false, filters: IMAGE_FILTERS });
    const files = Array.isArray(selected) ? selected : selected ? [selected] : [];
    addPages(files.map((file) => ({ id: uniqueId("image-page"), kind: "image", asset_path: file, width: 595, height: 842, rotation: 0 })));
  }

  function applyCropToAll() {
    const crop = activePage.crop;
    if (!crop) return;
    mutateAll(document.pages.filter((page) => crop.x < page.width && crop.y < page.height).map((page) => ({
      type: "update-page", id: page.id, changes: { crop: { ...crop, width: Math.min(crop.width, page.width - crop.x), height: Math.min(crop.height, page.height - crop.y) } },
    })));
  }

  async function runExport(command: string, target: string, manifest: DocumentEditManifestV1, exported?: PdfEditorDocument, signature?: Record<string, unknown>) {
    if (!inspection) return;
    const id = createRequestId(command);
    activeExport.current = { id, inspection, document: exported, unprotected: inspection.encrypted && !manifest.export_options.encryption };
    setExporting(true);
    setExportProgress(0);
    setOutputPath(null);
    setExportWarnings([]);
    setError(null);
    try {
      const accepted = await startEditorExport(id, inspection.path, target, manifest, password, signature);
      if (!accepted.ok) throw new Error(String(accepted.reason || "Could not start export"));
    } catch (reason) {
      setExporting(false);
      setError(reason instanceof Error ? reason.message : String(reason));
    }
    setSigning((current) => ({ ...current, password: "", passwordUsed: current.passwordUsed || Boolean(current.password) }));
  }

  async function extractSelectedPages() {
    if (!inspection || exporting) return;
    const pageIds = selectedPageIds.length ? selectedPageIds : [activePage.id];
    const pages = document.pages.filter((page) => pageIds.includes(page.id));
    if (!pages.length) return;
    const subset: PdfEditorDocument = { pages, objects: history.present.objects.filter((item) => pageIds.includes(item.page_id)), document_operations: document.document_operations };
    const options = { optimize, flattenForms: false, flattenAnnotations: false, postActions: [], allowFontFallback };
    let affected;
    try { affected = (await checkSignatures(inspection, toManifest(inspection, subset, options), password))?.affected ?? []; }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); return; }
    if (affected.length && !window.confirm(`${signatureCopy(language).extractAnyway}\n\n${affected.map((item) => describeSignature(item, language)).join("\n")}`)) return;
    const selected = await save({ defaultPath: `${inspection.name.replace(/\.pdf$/i, "")}-paginas.pdf`, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    if (!selected) return;
    await runExport("extract_pdf_pages", selected, toManifest(inspection, subset, { ...options, removeSignatures: affected.length > 0 }));
  }

  function openSignatures() {
    finishEditing();
    setPendingEdit(null);
    signingBefore.current = signing;
    setSignatureOpen(true);
  }

  /** Placing the stamp or the drawing hides the window, and it comes back with what was already chosen. */
  async function chooseDrawing(asStamp: boolean) {
    setSignatureOpen(false);
    setExportOpen(false);
    drawingNotice.current = asStamp;
    const drawing = await images.addFromDialog("signature_visual");
    if (asStamp && drawing) setSigning((current) => ({ ...current, stamp: "drawing", drawingId: drawing.id }));
    if (asStamp && !drawing) { drawingNotice.current = false; setSignatureOpen(true); }
  }

  async function exportPdf() {
    if (!inspection || exporting) return;
    if (!signatureCheck.ready) return;
    const invalidSigning = signingError(signing, signatureCheck.check, c, language, stampId);
    if (invalidSigning) { setError(invalidSigning); return; }
    const invalidProtection = protectionError(protection, c);
    if (invalidProtection) { setError(invalidProtection); return; }
    const selected = await save({ defaultPath: `${inspection.name.replace(/\.pdf$/i, "")}-editado.pdf`, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    if (!selected) return;
    const signature = toSignature(signing, history.present.pages, activeIndex, c, language, stampId);
    await runExport("export_pdf_session", selected, toManifest(inspection, history.present, { optimize, flattenForms, flattenAnnotations, postActions: outputsBlocked ? [] : postActions, allowFontFallback, encryption: toEncryption(protection), removeSignatures: Boolean(signatureCheck.check?.affected.length) }), history.present, signature);
  }

  const shapeNames: Record<string, string> = { rectangle: c.rectangle, ellipse: c.ellipse, line: c.line, arrow: c.arrow };
  const toolGroups: Array<{ label: string; tools: Array<{ id: ToolId; Icon: typeof Type; title: string; shortcut?: string }> }> = [
    { label: c.groupEdit, tools: [{ id: "select", Icon: MousePointer2, title: c.select, shortcut: "V" }, { id: "edit_text", Icon: TextCursorInput, title: c.edit, shortcut: "E" }, { id: "redaction", Icon: BoxSelect, title: c.redact, shortcut: "X" }] },
    { label: c.groupAnnotate, tools: [{ id: "highlight", Icon: Highlighter, title: c.highlight, shortcut: "H" }, { id: "underline", Icon: Underline, title: c.underline, shortcut: "U" }, { id: "strikeout", Icon: Strikethrough, title: c.strikeout, shortcut: "S" }, { id: "ink", Icon: Pencil, title: c.ink, shortcut: "P" }, { id: "note", Icon: MessageSquare, title: c.note, shortcut: "N" }, { id: "shape", Icon: Square, title: shapeNames[shapeKind], shortcut: "R" }] },
    { label: c.groupInsert, tools: [{ id: "text", Icon: Type, title: c.text, shortcut: "T" }, { id: "image", Icon: Image, title: c.image, shortcut: "I" }, { id: "signature_visual", Icon: FileSignature, title: c.signature }, { id: "stamp", Icon: Stamp, title: c.stamp }, { id: "link", Icon: Link, title: c.link, shortcut: "K" }] },
    { label: c.groupPages, tools: [{ id: "form_field", Icon: FormInput, title: c.form, shortcut: "F" }, { id: "crop", Icon: Crop, title: c.crop, shortcut: "C" }] },
  ];
  const tools = toolGroups.flatMap((group) => group.tools);

  if (passwordNeeded) return <section className="pdf-editor-shell pdf-editor-gate"><FileSignature size={38} /><h2>{c.password}</h2><p>{c.passwordHint}</p><input type="password" aria-label={c.certificatePassword} value={password} onChange={(event) => setPassword(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") submitPassword(); }} autoFocus /><button className="primary-button" onClick={submitPassword}>{c.open}</button>{error && <p className="pdf-editor-error">{error}</p>}</section>;
  if (loading || !inspection || !pdfDocument || !activePage) return <section className="pdf-editor-shell pdf-editor-gate"><div className="editor-spinner" /><h2>{c.loading}</h2>{error && <p className="pdf-editor-error">{error}</p>}<button className="secondary-button" onClick={closeEditor}>{c.back}</button></section>;

  const fontSourceOf = (page: PdfPageDescriptor) => page.kind === "source" && page.source_index !== undefined
    ? { path: page.source_path || inspection.path, pageIndex: page.source_index, password: page.source_path === inspection.path ? passwordRef.current : "", cacheKey: `${page.source_path || inspection.path}|${inspection.fingerprint}` }
    : undefined;
  const drawn = document.objects.filter((item) => item.type === "signature_visual");
  const stampDrawing = drawn.find((item) => item.id === stampId) || drawn.find((item) => item.page_id === activePage.id) || drawn[0];
  const drawingPage = stampDrawing ? document.pages.findIndex((page) => page.id === stampDrawing.page_id) : null;
  const pageSize = displaySize(activePage);
  const operations = document.document_operations;
  const surfaceActions: SurfaceActions = {
    pointerDown: handlePagePointerDown, pointerMove: handlePagePointerMove, pointerUp: handlePagePointerUp, cancelDrawing, chooseParagraph, chooseImage, chooseAnnotation,
    startEditing: (object, point) => { activatePage(object.page_id); startEditing(object, point); },
    doubleClick: images.doubleClicked, changeCrop: images.changeCrop,
    startDrag, startResize, drag: dragObject, finishDrag, cancelDrag, cycle: cycleSelection, changeText,
    endEditing: (id, exit) => { if (textSession.current?.id === id) finishEditing(exit); },
  };
  const areasOf = (pageId: string) => [
    ...(images.dropTarget?.pageId === pageId ? [{ className: "drop-target", bounds: images.dropTarget.bounds }] : []),
    ...(signing.enabled && signing.stamp === "text" && !signing.field && signing.area?.pageId === pageId ? [{ className: "signature-area", bounds: signing.area.bounds, text: c.stampText }] : []),
  ];
  const renderPage = (page: PdfPageDescriptor, index: number) => <PageSurface key={page.id} page={page} index={index} pageCount={document.pages.length} objects={objectsByPage.get(page.id) || NO_OBJECTS} matches={matchesByPage.get(page.id) || NO_MATCHES} currentMatch={matches[currentMatch]}
    operations={operations} mainPath={inspection.path} mainDocument={pdfDocument} fontSource={fontSourceOf(page)} zoom={zoom} tool={activeTool} selectedIds={selectedIds} editingTextId={editingTextId} editPoint={editClickPoint}
    draftBounds={draftBounds} draftPoints={page.id === drawPageId ? draftPoints : []} live={livePreview(page.id)} actions={surfaceActions} repeated={repeatedByPage.get(page.id)} crop={images.crop} areas={areasOf(page.id)} labels={c} />;
  const firstVisible = pageAt(layout, viewport.top - PAGE_MARGIN - OVERSCAN);
  const lastVisible = pageAt(layout, viewport.top + (viewport.height || 800) + OVERSCAN);
  // The page being edited stays alive out of view, or its text field would lose the focus.
  const editingPageId = document.objects.find((item) => item.id === editingTextId)?.page_id;
  const hint = editingTextId ? `${c.textEditHint} ${c.formatHint}.` : !drawing ? (selectedObject && isMovable(selectedObject, pageOf(selectedObject)) ? c.objectHint : c.editHint) : MARK_TOOLS.has(activeTool) ? c.markHint : activeTool === "crop" ? c.cropHint : activeTool === "signature_area" ? c.stampPlaceHint : c.drawHint;

  return <section className="pdf-editor-shell">
    <header className="pdf-editor-header">
      <div className="editor-document-title"><button className="icon-button" onClick={closeEditor} title={c.back} aria-label={c.back}><ArrowLeft size={18} /></button><FileSignature size={21} /><span><strong>{c.title}</strong><small>{fileName(inspection.path)}{isDirty ? " *" : ""}</small></span></div>
      <div className="editor-header-actions">
        <div className="editor-history"><button className="icon-button" aria-expanded={changesOpen} onClick={() => setChangesOpen((value) => !value)} title={c.changes} aria-label={c.changes}><GitCompare size={17} /></button><button className="icon-button" onClick={() => setFindKey((value) => value + 1)} title={`${c.find} (Ctrl+F)`} aria-label={c.find}><Search size={17} /></button><button className="icon-button" onClick={() => travel("undo")} disabled={!history.past.length} title={`${c.undo} (Ctrl+Z)`} aria-label={c.undo}><Undo2 size={17} /></button><button className="icon-button" onClick={() => travel("redo")} disabled={!history.future.length} title={`${c.redo} (Ctrl+Y)`} aria-label={c.redo}><Redo2 size={17} /></button></div>
        <div className="editor-save-actions"><button className="secondary-button compact" onClick={saveLocalProgress} title="Ctrl+S"><Save size={17} />{isDirty ? c.saveProgress : c.progressSaved}</button><button className="primary-button compact" onClick={() => { finishEditing(); setPendingEdit(null); setExportOpen(true); }}><FileOutput size={17} />{c.saveAs}</button></div>
      </div>
    </header>
    {recovered && !history.past.length && <RecoveredNotice recovered={recovered} language={language} labels={c} onContinue={() => setRecovered(null)} onSwitch={switchRecovered} />}
    {(hasExistingSignatures || inspection.has_xfa) && <div className="editor-warning"><span>{hasExistingSignatures ? c.signedWarning : c.xfaWarning}</span>{hasExistingSignatures && <button className="secondary-button compact" onClick={openSignatures}><FileSignature size={15} />{c.signView}</button>}</div>}
    {error && !exportOpen && <div className="editor-error-banner" role="alert"><span>{error}</span><button aria-label={c.close} onClick={() => setError(null)}>×</button></div>}
    {outputPath && <div className="editor-result-bar" role="status"><CheckCircle2 size={17} /><span title={outputPath}><strong>{c.exported}:</strong> {fileName(outputPath)}{exportedUnprotected && ` · ${c.exportedUnprotected}`}{weakCertificate && ` · ${signatureCopy(language).keyUsage}`}</span><button className="secondary-button compact" onClick={() => void openFile(outputPath).catch((reason) => setError(String(reason)))}><FileOutput size={15} />{c.openFile}</button><button className="secondary-button compact" onClick={() => void openPath(outputPath).catch((reason) => setError(String(reason)))}><FolderOpen size={15} />{c.openFolder}</button><button className="icon-button" aria-label={c.close} title={c.close} onClick={() => setOutputPath(null)}><X size={16} /></button></div>}
    <nav className="pdf-editor-toolbar" aria-label={c.tools}>
      {toolGroups.map((group) => <div className="tool-group" role="group" aria-label={group.label} key={group.label}>
        <div className="tool-group-buttons">{group.tools.map(({ id, Icon, title, shortcut }) => <Fragment key={id}>
          <button className={activeTool === id ? "active" : ""} aria-pressed={activeTool === id} onClick={() => chooseTool(id)} title={shortcut ? `${title} (${shortcut})` : title} aria-label={title}><Icon size={18} /><span>{title}</span></button>
          {id === "shape" && <select className="shape-select" aria-label={c.shape} value={shapeKind} onChange={(event) => { setShapeKind(event.target.value); chooseTool("shape"); }}>{Object.entries(shapeNames).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select>}
        </Fragment>)}</div>
        <small>{group.label}</small>
      </div>)}
    </nav>
    <div className="editor-text-hint" title={hint}>{hint}</div>
    {exportWarnings.length > 0 && <ExportWarnings warnings={exportWarnings} labels={c} onClose={() => setExportWarnings([])} onGo={(warning) => {
      const target = history.present.objects.find((item) => item.id === warning.object_id);
      if (target) { showPage(target.page_id); setSelectedIds([target.id]); } else if (warning.page) goToPage(warning.page - 1);
    }} />}
    {findOpen && <FindBar query={findQuery} replacement={replacement} count={matches.length} current={currentMatch} focusKey={findKey} labels={c} options={findOptions} onOptions={setFindOptions} reviewOpen={reviewOpen} onReview={() => setReviewOpen((value) => !value)} accepted={acceptedMatches.length}
      onQuery={setFindQuery} onReplacement={setReplacement} onStep={(direction) => showMatch(currentMatch + direction)} onReplace={replaceCurrent}
      onReplaceAll={() => void applyReplacement(acceptedMatches, true)} onClose={() => setFindKey(0)} />}
    {findOpen && reviewOpen && matches.length > 0 && <ReviewList matches={matches} skipped={skippedMatches} current={currentMatch} replacement={replacement} pageNumber={(id) => document.pages.findIndex((page) => page.id === id) + 1} onToggle={toggleMatches} onGo={showMatch} labels={c} />}
    {changesOpen && <ChangeList changes={changes} document={document} mainPath={inspection.path} mainDocument={pdfDocument} onGo={goToChange} onRevert={revertChange} onClose={() => setChangesOpen(false)} labels={c} />}
    {onRecognizeText && !scanNoticeClosed && isScanned(activePage, inspection.path) && <div className="editor-result-bar" role="status"><ScanText size={17} aria-hidden="true" /><span title={c.scannedPage}>{c.scannedPage}</span>
      <button className="secondary-button compact" onClick={() => { if (!isDirty || window.confirm(c.leaveUnsaved)) onRecognizeText(); }}>{c.recognizeText}</button>
      <button className="icon-button" aria-label={c.close} title={c.close} onClick={() => setScanNoticeClosed(true)}><X size={16} /></button></div>}
    <div className="pdf-editor-grid">
      <aside className="page-sidebar">
        <SidebarTabs tab={sidebarTab} onTab={setSidebarTab} labels={c} />
        <div className="sidebar-panel" id="sidebar-panel" role="tabpanel" aria-labelledby={`sidebar-tab-${sidebarTab}`}>
          {sidebarTab === "pages" && <>
            <div className="panel-heading"><strong>{c.pages}</strong><span>{selectedPageIds.length > 1 ? `${selectedPageIds.length}/${document.pages.length}` : document.pages.length}</span></div>
            <div className="page-actions">{([[c.blank, FilePlus2, () => addPages([{ id: uniqueId("blank"), kind: "blank", width: activePage.width, height: activePage.height, rotation: 0 }])], [c.importPdf, ListPlus, () => void importPdfPages()], [c.imagePage, FileImage, () => void addImagePages()], [c.extractPages, FileOutput, () => void extractSelectedPages()]] as const).map(([title, Icon, action]) => <button key={title} onClick={action} title={title} aria-label={title}><Icon size={16} /></button>)}</div>
            <ThumbnailList pages={document.pages} activePageId={activePage.id} selectedPageIds={selectedPageIds} mainPath={inspection.path} mainDocument={pdfDocument} onSelect={selectPage} onReorder={(id, targetIndex) => mutate({ type: "reorder-page", id, targetIndex })} labels={c} />
            <div className="page-manage"><button title={c.rotate} aria-label={c.rotate} onClick={rotateSelectedPages}><RotateCw size={16} /></button><button title={c.duplicate} aria-label={c.duplicate} onClick={duplicateSelectedPages}><Copy size={16} /></button><button title={c.delete} aria-label={c.delete} onClick={deleteSelectedPages}><Trash2 size={16} /></button></div>
          </>}
          {sidebarTab === "bookmarks" && <BookmarkPanel bookmarks={currentBookmarks(operations, inspection, document.pages)} pages={document.pages} activePageId={activePage.id} onChange={(bookmarks) => mutate({ type: "document-operations", changes: { bookmarks } })} onGo={showPage} labels={c} />}
          {sidebarTab === "annotations" && <AnnotationPanel pages={document.pages} objects={document.objects} selectedId={selectedObject?.id} onSelect={(page, annotation) => { if (page.id !== activePage.id) showPage(page.id); chooseAnnotation(page, annotation); }} onRestore={(id) => mutate({ type: "remove-objects", ids: [id] })} labels={c} />}
        </div>
      </aside>
      <main ref={workspaceRef} className="pdf-page-workspace" onScroll={trackScroll}>
        {continuous
          ? <div className="page-column" style={{ width: layout.width, height: layout.height }}>{document.pages.map((page, index) => {
            if ((index < firstVisible || index > lastVisible) && page.id !== editingPageId) return null;
            const width = displaySize(page).width * zoom;
            return <div key={page.id} className="page-frame" style={{ top: layout.tops[index], left: (layout.width - width) / 2, width, height: layout.heights[index] }}>{renderPage(page, index)}</div>;
          })}</div>
          : <div className="page-frame" style={{ width: pageSize.width * zoom, height: pageSize.height * zoom }}>{renderPage(activePage, activeIndex)}</div>}
      </main>
      <aside ref={propertiesRef} className="properties-sidebar">
        <div className="panel-heading"><strong>{selectedObject ? `${c.properties}${selectedIds.length > 1 ? ` (${selectedIds.length})` : ""}` : c.overview}</strong>{selectedObject && <div className="object-arrange-actions">
          {selectedIds.length > 1 && ([[c.alignLeft, AlignLeft, "left"], [c.alignCenter, AlignCenter, "center"], [c.alignRight, AlignRight, "right"]] as const).map(([title, Icon, mode]) => <button key={mode} className="icon-button" onClick={() => alignSelection(mode)} title={title} aria-label={title}><Icon size={15} /></button>)}
          <button className="icon-button" onClick={() => moveSelectionLayer(-1)} title={c.backward} aria-label={c.backward}><ArrowDown size={15} /></button><button className="icon-button" onClick={() => moveSelectionLayer(1)} title={c.forward} aria-label={c.forward}><ArrowUp size={15} /></button>
          <button className="icon-button" onClick={() => updateSelected({ locked: !selectedObject.locked })} title={selectedObject.locked ? c.unlock : c.lock} aria-label={selectedObject.locked ? c.unlock : c.lock}>{selectedObject.locked ? <Lock size={15} /> : <Unlock size={15} />}</button>
        </div>}</div>
        {selectedObject
          ? <ObjectProperties key={selectedObject.id} object={selectedObject} onChange={updateSelected} onDelete={() => deleteObjects(selectedIds)} onRevert={() => { setEditingTextId(null); mutate({ type: "remove-objects", ids: [selectedObject.id] }); setSelectedIds([]); }} onReplaceImage={() => void images.replaceFromDialog(selectedObject)} onRestoreProportions={() => void restoreProportions(selectedObject)} labels={c}
              imageTools={isImage(selectedObject) && <ImageTools item={selectedObject} page={pageOf(selectedObject) || activePage} crop={images.crop} onChange={updateSelected} onStartCrop={() => void images.beginCrop()} onCrop={images.changeCrop} onApplyCrop={images.applyCrop} onCancelCrop={images.cancelCrop} labels={c} />} />
          : <DocumentPanel inspection={inspection} operations={operations} onOperations={updateOperations} page={activePage} onDrawCrop={() => chooseTool("crop")} onApplyCropToAll={applyCropToAll} onRemoveCrop={() => mutate({ type: "update-page", id: activePage.id, changes: { crop: undefined } })} labels={c} />}
      </aside>
    </div>
    {selectedObject && selectedIds.length === 1 && (selectedObject.type === "edit_text" || selectedObject.type === "text") && !selectedObject.locked && !drawing && !exportOpen && !Object.keys(draftBounds).length
      && <FormatBar key={selectedObject.id} object={selectedObject} page={document.pages.find((page) => page.id === selectedObject.page_id)} area={workspaceRef} labels={c} onChange={(changes, field) => updateSelected(changes, textSession.current?.id === selectedObject.id ? undefined : field, textSession.current?.key)} />}
    {(notice || fontNotice) && <div className="editor-notice" role="alert"><span>{notice || fontNotice}</span><button className="icon-button" aria-label={c.close} title={c.close} onClick={() => { if (notice) setNotice(null); else setFontNotice(null); }}><X size={16} /></button></div>}
    <footer className="pdf-editor-status">
      <form className="page-jump" onSubmit={(event) => { event.preventDefault(); const page = Number(pageInput); if (Number.isInteger(page) && page > 0) goToPage(page - 1); setPageInput(null); }}><input aria-label={c.goToPage} title={`${c.goToPage} (PageUp / PageDown)`} inputMode="numeric" value={pageInput ?? String(activeIndex + 1)} onFocus={(event) => event.target.select()} onChange={(event) => setPageInput(event.target.value)} onBlur={() => setPageInput(null)} /><span>/ {document.pages.length}</span>{exporting && <span className="export-status">{c.processing} {exportProgress}%</span>}</form>
      <div>{([[c.continuousView, Rows2, true], [c.singleView, File, false]] as const).map(([title, Icon, value]) => <button key={title} className="view-toggle" aria-pressed={continuous === value} onClick={() => { if (continuous !== value) changeView(value); }} title={title} aria-label={title}><Icon size={16} /></button>)}<i className="status-divider" />{([[c.fitWidth, MoveHorizontal, () => fitZoom("width")], [c.fitPage, Maximize, () => fitZoom("page")]] as const).map(([title, Icon, action]) => <button key={title} onClick={action} title={title} aria-label={title}><Icon size={16} /></button>)}<button onClick={() => setZoom((value) => clampZoom(value / 1.1))} title={`${c.zoomOut} (Ctrl+-)`} aria-label={c.zoomOut}><ZoomOut size={16} /></button><button className="zoom-value" onClick={() => setZoom(1)} title={`${c.actualSize} (Ctrl+0)`}>{Math.round(zoom * 100)}%</button><button onClick={() => setZoom((value) => clampZoom(value * 1.1))} title={`${c.zoomIn} (Ctrl++)`} aria-label={c.zoomIn}><ZoomIn size={16} /></button></div>
    </footer>
    {signatureOpen && <SignatureWindow value={signing} onChange={(changes) => setSigning((current) => ({ ...current, ...changes }))} inspection={inspection} pages={document.pages} activeIndex={activeIndex}
      drawingPage={drawingPage} stampId={stampId} check={signatureCheck.check} ready={signatureCheck.ready} error={signatureCheck.error} labels={c} language={language}
      onCancel={() => { setSigning(signingBefore.current || NO_SIGNING); setSignatureOpen(false); }} onDone={() => setSignatureOpen(false)}
      onSign={() => { setSignatureOpen(false); setExportOpen(true); void exportPdf(); }}
      onPlaceStamp={() => { setSignatureOpen(false); setExportOpen(false); setSelectedIds([]); setActiveTool("signature_area"); }} onChooseDrawing={(asStamp) => void chooseDrawing(asStamp)} />}
    {exportOpen && !signatureOpen && <div className="editor-modal-backdrop"><section className="editor-export-modal" role="dialog" aria-modal="true" aria-labelledby="pdf-export-title">
      <h2 id="pdf-export-title">{c.saveAs}</h2>
      <p className="export-modal-description">{c.exportDescription}</p>

      <section className="export-section">
        <details className="export-changes"><summary><strong>{c.changesDescription} ({changes.length})</strong></summary>
          <ChangeList changes={changes} document={history.present} mainPath={inspection.path} mainDocument={pdfDocument} onGo={goToChange} onRevert={revertChange} labels={c} /></details>
      </section>

      <section className="export-section">
        <div className="export-section-heading"><strong>{c.compression}</strong><small>{c.compressionDescription}</small></div>
        <div className="export-choice-grid" role="radiogroup" aria-label={c.compression}>
          <label className={`export-choice ${optimize ? "selected" : ""}`}><input type="radio" name="pdf-compression" checked={optimize} onChange={() => setOptimize(true)} /><span><strong>{c.compressed}</strong><small>{c.compressedDescription}</small></span></label>
          <label className={`export-choice ${!optimize ? "selected" : ""}`}><input type="radio" name="pdf-compression" checked={!optimize} onChange={() => setOptimize(false)} /><span><strong>{c.uncompressed}</strong><small>{c.uncompressedDescription}</small></span></label>
        </div>
      </section>

      <section className="export-section">
        <div className="export-section-heading"><strong>{c.documentOptions}</strong><small>{c.documentOptionsDescription}</small></div>
        <div className="export-check-list">
          <label className="export-check"><input type="checkbox" checked={flattenAnnotations} onChange={(event) => setFlattenAnnotations(event.target.checked)} /><span><strong>{c.flattenAnnotations}</strong><small>{c.flattenAnnotationsDescription}</small></span></label>
          <label className="export-check"><input type="checkbox" checked={allowFontFallback} onChange={(event) => setAllowFontFallback(event.target.checked)} /><span><strong>{c.allowFontFallback}</strong><small>{c.allowFontFallbackDescription}</small></span></label>
          <label className="export-check"><input type="checkbox" checked={flattenForms} onChange={(event) => setFlattenForms(event.target.checked)} /><span><strong>{c.flattenForms}</strong><small>{c.flattenFormsDescription}</small></span></label>
        </div>
      </section>

      <section className="export-section">
        <div className="export-section-heading"><strong>{c.additionalOutputs}</strong><small>{outputsBlocked ? c.outputsNeedNoPassword : c.additionalOutputsDescription}</small></div>
        <div className="post-action-grid">
          {([['images', c.outputImages], ['word', 'Word (.docx)'], ['text', c.outputText], ['embedded_images', c.outputEmbeddedImages]] as const).map(([action, label]) => <label className="export-check" key={action}><input type="checkbox" disabled={outputsBlocked} checked={!outputsBlocked && postActions.includes(action)} onChange={(event) => setPostActions((current) => event.target.checked ? [...current, action] : current.filter((item) => item !== action))} /><span>{label}</span></label>)}
        </div>
      </section>

      <ProtectionSettings value={protection} onChange={setProtection} sourceProtected={inspection.encrypted && !keepsSourcePassword} labels={c} />

      <SigningSummary value={signing} onChange={(changes) => setSigning((current) => ({ ...current, ...changes }))} onOpen={openSignatures} check={signatureCheck.check} ready={signatureCheck.ready} error={signatureCheck.error} labels={c} language={language} />

      {error && <div ref={revealError} className="editor-error-banner" role="alert">{error}</div>}
      {exporting && <div className="editor-export-progress"><span style={{ width: `${exportProgress}%` }} /></div>}
      <div className="modal-actions"><button className="secondary-button" onClick={() => { if (exporting && activeExport.current) void cancelOperation(activeExport.current.id); else { setExportOpen(false); setProtection(NO_PROTECTION); setSigning(NO_SIGNING); } }}>{c.cancel}</button><button className="primary-button" disabled={exporting || !signatureCheck.ready} onClick={() => void exportPdf()}><Save size={16} />{c.export}</button></div>
    </section></div>}
  </section>;
}
