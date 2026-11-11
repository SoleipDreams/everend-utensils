import { Fragment, useCallback, useEffect, useMemo, useReducer, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open, save } from "@tauri-apps/plugin-dialog";
import {
  AlignCenter, AlignLeft, AlignRight, ArrowDown, ArrowLeft, ArrowUp, BoxSelect, CheckSquare, ChevronDown, Circle, Copy,
  Download, FileImage, FilePlus2, FileSignature, FormInput, Highlighter, Image, Italic, Link, ListPlus,
  Lock, MessageSquare, Minus, MousePointer2, PenLine, Redo2, RotateCw, Save, Scissors, Square, Stamp,
  Strikethrough, TextCursorInput, Trash2, Type, Underline, Undo2, Unlock, ZoomIn, ZoomOut,
} from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { authorizePdfPath, cancelOperation, createRequestId, openPath, readPdfBytes, requestBridge, startEditorExport } from "../bridge";
import type { BridgeEvent } from "../types";
import type { Language } from "../i18n";
import { PDFCanvas } from "./PDFCanvas";
import { RichTextEditor, RichTextPreview } from "./RichTextEditor";
import { groupTextLines, paragraphAlignment } from "./textLayout";
import { localDraftKey, refreshDraftInspection, saveLocalPdfDraft } from "./drafts";
import { createHistory, createObject, historyReducer } from "./store";
import type { DocumentEditManifestV1, PdfBounds, PdfEditorDocument, PdfEditorObject, PdfInspection, PdfObjectType, PdfPageDescriptor } from "./types";
import "./editor.css";

type Props = { path: string; language: Language; onClose: () => void };
type ToolId = "select" | PdfObjectType;

const labels = {
  es: {
    title: "Editor PDF", back: "Volver", loading: "Preparando el documento...", password: "Este PDF esta protegido",
    passwordHint: "Introduce la contrasena para abrirlo. No se guardara.", open: "Abrir", wrongPassword: "No se pudo abrir el PDF.",
    pages: "Paginas", properties: "Propiedades", document: "Documento", overview: "Resumen del documento", overviewDescription: "Consulta la estructura del PDF antes de empezar a editarlo.", saveAs: "Guardar como", saveProgress: "Guardar progreso", progressSaved: "Progreso guardado", exported: "PDF exportado",
    select: "Seleccionar", text: "Texto", edit: "Editar texto", image: "Imagen", signature: "Firma visual", ink: "Lapiz",
    highlight: "Resaltar", underline: "Subrayar", strikeout: "Tachar", rectangle: "Rectangulo", ellipse: "Elipse", line: "Linea",
    arrow: "Flecha", note: "Nota", link: "Enlace", redact: "Redactar", stamp: "Sello", form: "Formulario",
    undo: "Deshacer", redo: "Rehacer", delete: "Eliminar", duplicate: "Duplicar", rotate: "Rotar", blank: "Pagina en blanco",
    importPdf: "Importar PDF", imagePage: "Pagina desde imagen", extractPages: "Extraer paginas seleccionadas", crop: "Recorte de pagina", watermark: "Marca de agua", header: "Encabezado", footer: "Pie",
    numbers: "Numerar paginas", metadata: "Metadatos", fonts: "Fuentes", images: "Imagenes", textElements: "Elementos de texto", noFonts: "No se detectaron fuentes", noImages: "No se detectaron imagenes", flattenForms: "Aplanar formularios", flattenAnnotations: "Aplanar anotaciones",
    optimize: "Optimizar", exportDescription: "Configura la compresion, las opciones del documento y los archivos adicionales.", compression: "Compresion", compressionDescription: "Elige si quieres priorizar un archivo mas pequeno o conservar el contenido sin comprimir.", compressed: "Con compresion", compressedDescription: "Reduce el tamano del PDF aplicando optimizacion y compresion de streams.", uncompressed: "Sin compresion", uncompressedDescription: "No comprime los streams. Puede generar un archivo mas grande.", documentOptions: "Opciones del documento", documentOptionsDescription: "Decide como tratar anotaciones y campos antes de exportar.", flattenAnnotationsDescription: "Integra las anotaciones en el contenido final del PDF.", flattenFormsDescription: "Convierte los campos rellenables en contenido fijo.", additionalOutputs: "Archivos adicionales", additionalOutputsDescription: "Genera copias utiles junto con el PDF exportado.", alsoGenerate: "Generar tambien", signatureDescription: "Anade una firma digital PAdES al documento exportado.", enableSignature: "Activar firma digital PAdES", digitalSign: "Firma digital PAdES", certificate: "Certificado P12/PFX", certificatePassword: "Contrasena",
    tsa: "TSA opcional", visibleSignature: "Firma visible", export: "Exportar PDF", cancel: "Cancelar", noSelection: "Selecciona un objeto",
    signaturePosition: "Posicion de la firma (puntos PDF)",
    signedWarning: "Este PDF contiene firmas. Editarlo puede invalidarlas.", xfaWarning: "Los formularios XFA se muestran, pero no son editables.",
  },
  en: {
    title: "PDF Editor", back: "Back", loading: "Preparing document...", password: "This PDF is protected",
    passwordHint: "Enter its password. It will not be stored.", open: "Open", wrongPassword: "The PDF could not be opened.",
    pages: "Pages", properties: "Properties", document: "Document", overview: "Document overview", overviewDescription: "Review the PDF structure before you start editing it.", saveAs: "Save as", saveProgress: "Save progress", progressSaved: "Progress saved", exported: "PDF exported",
    select: "Select", text: "Text", edit: "Edit text", image: "Image", signature: "Visual signature", ink: "Pen",
    highlight: "Highlight", underline: "Underline", strikeout: "Strike out", rectangle: "Rectangle", ellipse: "Ellipse", line: "Line",
    arrow: "Arrow", note: "Note", link: "Link", redact: "Redact", stamp: "Stamp", form: "Form field",
    undo: "Undo", redo: "Redo", delete: "Delete", duplicate: "Duplicate", rotate: "Rotate", blank: "Blank page",
    importPdf: "Import PDF", imagePage: "Image page", extractPages: "Extract selected pages", crop: "Page crop", watermark: "Watermark", header: "Header", footer: "Footer",
    numbers: "Page numbers", metadata: "Metadata", fonts: "Fonts", images: "Images", textElements: "Text elements", noFonts: "No fonts detected", noImages: "No images detected", flattenForms: "Flatten forms", flattenAnnotations: "Flatten annotations",
    optimize: "Optimize", exportDescription: "Configure compression, document options, and additional files.", compression: "Compression", compressionDescription: "Choose whether to prioritize a smaller file or keep the content uncompressed.", compressed: "Compressed", compressedDescription: "Reduces the PDF size with stream compression and optimization.", uncompressed: "Uncompressed", uncompressedDescription: "Leaves streams uncompressed. The resulting file may be larger.", documentOptions: "Document options", documentOptionsDescription: "Choose how annotations and fields should be handled before export.", flattenAnnotationsDescription: "Bakes annotations into the final PDF content.", flattenFormsDescription: "Turns fillable fields into fixed content.", additionalOutputs: "Additional files", additionalOutputsDescription: "Generate useful copies alongside the exported PDF.", alsoGenerate: "Also generate", signatureDescription: "Add a PAdES digital signature to the exported document.", enableSignature: "Enable PAdES digital signature", digitalSign: "PAdES digital signature", certificate: "P12/PFX certificate", certificatePassword: "Password",
    tsa: "Optional TSA", visibleSignature: "Visible signature", export: "Export PDF", cancel: "Cancel", noSelection: "Select an object",
    signaturePosition: "Signature position (PDF points)",
    signedWarning: "This PDF contains signatures. Editing it may invalidate them.", xfaWarning: "XFA forms are visible but not editable.",
  },
};

function pdfFontName(font: string, flags: number) {
  const bold = Boolean(flags & 16) || /bold/i.test(font);
  const italic = Boolean(flags & 2) || /italic|oblique/i.test(font);
  const family = (flags & 8) || /courier|mono/i.test(font) ? "cour" : (flags & 4) || /times|serif/i.test(font) ? "ti" : "helv";
  if (family === "ti") return bold ? (italic ? "tibi" : "tibo") : (italic ? "tiit" : "tiro");
  if (family === "cour") return bold ? (italic ? "cobi" : "cobo") : (italic ? "coit" : "cour");
  return bold ? (italic ? "hebi" : "hebo") : (italic ? "heit" : "helv");
}
function previewTextStyle(item: PdfEditorObject, zoom: number) {
  const fontName = item.style.font_name || "helv";
  const family = fontName.startsWith("ti") ? "Times New Roman" : fontName.startsWith("co") ? "Courier New" : "Arial";
  const bold = /bo|bi$/.test(fontName);
  const italic = /it|bi$/.test(fontName);
  const size = item.style.font_size || 14;
  const canvas = window.document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (ctx) ctx.font = `${italic ? "italic " : ""}${bold ? "bold " : ""}${size}px "${family}"`;
  const original = String(item.payload.original_text || "");
  const originalBounds = item.payload.original_bounds as PdfBounds[] | undefined;
  const measured = ctx && !original.includes("\n") ? ctx.measureText(original).width : 0;
  const scale = measured && originalBounds?.length === 1 ? originalBounds[0].width / measured : 1;
  return { fontSize: size * zoom, fontFamily: family, fontWeight: bold ? 700 : 400, fontStyle: italic ? "italic" : "normal", transform: `scaleX(${scale})`, transformOrigin: "top left", lineHeight: 1, whiteSpace: original.includes("\n") ? "pre-wrap" as const : "pre" as const };
}

function copyFor(language: Language) { return language === "es" ? labels.es : labels.en; }
function fileName(path: string) { return path.split(/[\\/]/).pop() || path; }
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

function toManifest(inspection: PdfInspection, document: PdfEditorDocument, options: { optimize: boolean; flattenForms: boolean; flattenAnnotations: boolean; postActions: DocumentEditManifestV1["export_options"]["post_actions"]; allowFontFallback?: boolean }): DocumentEditManifestV1 {
  return {
    schema_version: 1,
    source: { path: inspection.path, fingerprint: inspection.fingerprint },
    pages: document.pages,
    objects: document.objects,
    document_operations: document.document_operations,
    export_options: {
      optimize: options.optimize,
      flatten_forms: options.flattenForms,
      flatten_annotations: options.flattenAnnotations,
      post_actions: options.postActions,
      allow_font_fallback: Boolean(options.allowFontFallback),
    },
  };
}

export default function PDFEditor({ path, language, onClose }: Props) {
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
  const [allowFontFallback, setAllowFontFallback] = useState(false);
  const [flattenForms, setFlattenForms] = useState(false);
  const [flattenAnnotations, setFlattenAnnotations] = useState(false);
  const [signEnabled, setSignEnabled] = useState(false);
  const [certificatePath, setCertificatePath] = useState("");
  const [certificatePassword, setCertificatePassword] = useState("");
  const [tsaUrl, setTsaUrl] = useState("");
  const [visibleSignature, setVisibleSignature] = useState(true);
  const [postActions, setPostActions] = useState<DocumentEditManifestV1["export_options"]["post_actions"]>([]);
  const workspaceRef = useRef<HTMLElement>(null);
  const passwordCallback = useRef<((password: string) => void) | null>(null);
  const passwordRef = useRef("");
  const activeExportId = useRef<string | null>(null);
  const activeExportPurpose = useRef<"document" | "extract">("document");
  const savedSnapshot = useRef("");
  const dragState = useRef<{ id: string; startX: number; startY: number; bounds: Record<string, PdfBounds>; mode: "move" | "resize" } | null>(null);
  const copiedObject = useRef<PdfEditorObject | null>(null);
  const [draftBounds, setDraftBounds] = useState<Record<string, PdfBounds>>({});
  const inkPoints = useRef<Array<[number, number]>>([]);
  const [editingTextId, setEditingTextId] = useState<string | null>(null);
  const editClickPoint = useRef<{ x: number; y: number } | null>(null);
  const [draftInk, setDraftInk] = useState<Array<[number, number]>>([]);

  const document = history.present;
  const activePage = document.pages.find((page) => page.id === activePageId) || document.pages[0];
  const selectedObject = document.objects.find((item) => item.id === selectedIds[0]);
  const [hoveredParagraphId, setHoveredParagraphId] = useState<number | null>(null);
  const [hoveredImageId, setHoveredImageId] = useState<string | null>(null);
  const paragraphRegions = useMemo(() => {
    const groups = new Map<number, { bounds: PdfBounds; block: NonNullable<PdfPageDescriptor["text_blocks"]>[number] }>();
    for (const [index, block] of (activePage?.text_blocks || []).entries()) {
      const id = block.paragraph_id ?? -(index + 2);
      const previous = groups.get(id);
      if (!previous) groups.set(id, { bounds: { ...block.bounds }, block });
      else {
        const x = Math.min(previous.bounds.x, block.bounds.x);
        const y = Math.min(previous.bounds.y, block.bounds.y);
        const right = Math.max(previous.bounds.x + previous.bounds.width, block.bounds.x + block.bounds.width);
        const bottom = Math.max(previous.bounds.y + previous.bounds.height, block.bounds.y + block.bounds.height);
        groups.set(id, { ...previous, bounds: { x, y, width: right - x, height: bottom - y } });
      }
    }
    return [...groups].map(([id, region]) => ({ id, ...region }));
  }, [activePage]);
  const hasExistingSignatures = inspection?.signatures.some((signature) => signature.signed) ?? false;
  const isDirty = inspection ? JSON.stringify(document) !== savedSnapshot.current : false;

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
        try {
          const draft = window.localStorage.getItem(localDraftKey(details.path, details.fingerprint));
          if (draft) {
            const parsed = JSON.parse(draft) as { document?: PdfEditorDocument };
            if (parsed.document && Array.isArray(parsed.document.pages) && Array.isArray(parsed.document.objects)) {
              restored = refreshDraftInspection(parsed.document, initial, details.path);
            }
          }
        } catch { /* Ignore unavailable or invalid local drafts. */ }
        setPdfDocument(pdf);
        setInspection(details);
        dispatch({ type: "reset", document: restored });
        setActivePageId(restored.pages[0]?.id || "");
        setSelectedPageIds(restored.pages[0] ? [restored.pages[0].id] : []);
        savedSnapshot.current = JSON.stringify(restored);
        setPasswordNeeded(false);
      } catch (reason) {
        if (!disposed) setError(reason instanceof Error ? reason.message : c.wrongPassword);
      } finally {
        if (!disposed && !passwordCallback.current) setLoading(false);
      }
    }
    void loadDocument();
    return () => { disposed = true; loadingTask?.destroy(); };
  // The PDF should only be opened again when its path changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  useEffect(() => {
    const workspace = workspaceRef.current;
    if (!workspace) return;
    const handleWheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      if (event.deltaY === 0) return;
      setZoom((value) => Math.min(2.5, Math.max(0.35, value * (event.deltaY < 0 ? 1.1 : 1 / 1.1))));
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
    let unlisten: (() => void) | undefined;
    getCurrentWindow().onCloseRequested((event) => {
      if (isDirty && !window.confirm(language === "es" ? "Hay cambios sin guardar. ¿Cerrar?" : "There are unsaved changes. Close?")) event.preventDefault();
    }).then((cleanup) => { unlisten = cleanup; });
    return () => { window.removeEventListener("beforeunload", closeHandler); unlisten?.(); };
  }, [isDirty, language]);

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    listen<BridgeEvent>("bridge-event", ({ payload }) => {
      if (payload.id !== activeExportId.current) return;
      if (payload.type === "progress") setExportProgress(Number(payload.value || 0));
      if (payload.type === "error") { setExporting(false); setError(payload.reason || "Export failed"); }
      if (payload.type === "result" && payload.ok) {
        setExporting(false);
        setExportOpen(false);
        setOutputPath(payload.output_files?.[0] || null);
        if (activeExportPurpose.current === "document") {
          savedSnapshot.current = JSON.stringify(document);
          if (inspection) {
            try { saveLocalPdfDraft(inspection.path, inspection.fingerprint, document); }
            catch { /* A successful PDF export remains successful if local storage is full. */ }
          }
        }
      }
    }).then((cleanup) => { unlisten = cleanup; });
    return () => unlisten?.();
  }, [document]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const target = event.target as HTMLElement;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") { event.preventDefault(); saveLocalProgress(); return; }
      if (target.matches("input, textarea, select") || target.isContentEditable || target.closest('[contenteditable="true"]')) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") { event.preventDefault(); dispatch({ type: event.shiftKey ? "redo" : "undo" }); }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "y") { event.preventDefault(); dispatch({ type: "redo" }); }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c" && selectedObject) { event.preventDefault(); copiedObject.current = selectedObject; }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "v" && copiedObject.current) {
        event.preventDefault();
        const copy = { ...copiedObject.current, id: crypto.randomUUID(), page_id: activePageId, bounds: { ...copiedObject.current.bounds, x: copiedObject.current.bounds.x + 12, y: copiedObject.current.bounds.y + 12 }, z_index: document.objects.length + 1 };
        dispatch({ type: "mutate", mutation: { type: "add-object", object: copy } });
        setSelectedIds([copy.id]);
      }
      if (event.key === "Delete" && selectedIds.length) { dispatch({ type: "mutate", mutation: { type: "remove-objects", ids: selectedIds } }); setSelectedIds([]); }
      if (event.key === "Escape") { setActiveTool("select"); setSelectedIds([]); }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activePageId, document.objects.length, selectedIds, selectedObject, document, inspection]);

  function saveLocalProgress() {
    if (!inspection) return;
    try {
      saveLocalPdfDraft(inspection.path, inspection.fingerprint, document);
      savedSnapshot.current = JSON.stringify(document);
      setError(null);
    } catch {
      setError(language === "es" ? "No se pudo guardar el progreso local. Puede faltar espacio de almacenamiento." : "Could not save local progress. Storage may be full.");
    }
  }

  const closeEditor = useCallback(() => {
    if (!isDirty || window.confirm(language === "es" ? "Hay cambios sin guardar localmente. ¿Salir del editor?" : "There are changes not saved locally. Leave the editor?")) onClose();
  }, [isDirty, language, onClose]);

  function submitPassword() {
    if (!passwordCallback.current) return;
    setLoading(true);
    setPasswordNeeded(false);
    const callback = passwordCallback.current;
    passwordCallback.current = null;
    passwordRef.current = password;
    callback(password);
  }

  function addObject(type: PdfObjectType, overrides: Partial<PdfEditorObject> = {}) {
    if (!activePage) return;
    const object = createObject(activePage.id, type, document.objects.length + 1, overrides);
    dispatch({ type: "mutate", mutation: { type: "add-object", object } });
    setSelectedIds([object.id]);
    if (type === "edit_text") setEditingTextId(object.id);
    else setActiveTool("select");
  }

  async function addImage(type: "image" | "signature_visual") {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "Images", extensions: ["png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"] }] });
    if (typeof selected === "string") addObject(type, { payload: { path: selected, keep_proportion: true } });
  }

  function handlePagePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (!activePage) return;
    if (event.target !== event.currentTarget) {
      if ((event.target as HTMLElement).closest(".text-hit-area, .image-hit-area")) event.stopPropagation();
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - rect.left) / zoom;
    const y = (event.clientY - rect.top) / zoom;
    if (activeTool === "select") { setSelectedIds([]); return; }
    if (activeTool === "ink") {
      event.currentTarget.setPointerCapture(event.pointerId);
      inkPoints.current = [[x, y]];
      setDraftInk([[x, y]]);
      return;
    }
    if (activeTool === "image" || activeTool === "signature_visual" || activeTool === "edit_text") return;
    const objectOverrides: Partial<PdfEditorObject> = {
      bounds: { x, y, width: 150, height: activeTool === "text" ? 42 : 90 },
      payload: activeTool === "shape" ? { shape: shapeKind } : activeTool === "note" ? { text: "Nota" } : activeTool === "link" ? { url: "https://" } : activeTool === "form_field" ? { field_type: "text", name: uniqueId("field"), value: "" } : {},
    };
    if (activeTool === "redaction") objectOverrides.style = { fill: "#000000", color: "#000000", opacity: 1 };
    const object = createObject(activePage.id, activeTool, document.objects.length + 1, objectOverrides);
    dispatch({ type: "mutate", mutation: { type: "add-object", object } });
    setSelectedIds([object.id]);
    setActiveTool("select");
  }

  function handlePagePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (activeTool !== "ink" || !inkPoints.current.length) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const point: [number, number] = [(event.clientX - rect.left) / zoom, (event.clientY - rect.top) / zoom];
    inkPoints.current.push(point);
    setDraftInk([...inkPoints.current]);
  }

  function handlePagePointerUp() {
    if (activeTool !== "ink" || inkPoints.current.length < 2 || !activePage) return;
    const points = [...inkPoints.current];
    inkPoints.current = [];
    setDraftInk([]);
    addObject("ink", { bounds: { x: 0, y: 0, width: activePage.width, height: activePage.height }, payload: { points } });
  }

  function chooseTextBlock(page: PdfPageDescriptor, block: NonNullable<PdfPageDescriptor["text_blocks"]>[number], paragraph = false) {
    if (activeTool !== "select" && !["edit_text", "highlight", "underline", "strikeout", "redaction"].includes(activeTool)) return;
    const isEditText = activeTool === "select" || activeTool === "edit_text";
    const objectType: PdfObjectType = isEditText ? "edit_text" : activeTool as PdfObjectType;
    const paragraphParts = paragraph && block.paragraph_id !== undefined
      ? (page.text_blocks || []).filter((part) => part.paragraph_id === block.paragraph_id) : [block];
    const lines = groupTextLines(paragraphParts);
    const parts = lines.flat();
    const x = Math.min(...parts.map((part) => part.bounds.x));
    const y = Math.min(...parts.map((part) => part.bounds.y));
    const right = Math.max(...parts.map((part) => part.bounds.x + part.bounds.width));
    const bottom = Math.max(...parts.map((part) => part.bounds.y + part.bounds.height));
    let text = "";
    const runs = lines.flatMap((line, lineIndex) => line.map((part, partIndex) => {
      const lineBreak = lineIndex > 0 && partIndex === 0;
      const separator = lineBreak && text && !/\s$/.test(text) && !/^\s/.test(part.text) ? " " : "";
      const runText = separator + part.text;
      text += runText;
      return { text: runText, font: part.font, font_xref: part.font_xref, size: part.size, color: part.color, flags: part.flags || 0, bounds: part.bounds, origin: part.origin, ascender: part.ascender, descender: part.descender };
    }));
    addObject(objectType, {
      page_id: page.id,
      bounds: { x, y, width: right - x, height: bottom - y },
      payload: isEditText ? { text, original_text: text, runs, original_runs: runs, original_bounds: parts.map((part) => part.bounds), original_origin: parts.length === 1 ? block.origin : undefined } : {},
      style: isEditText
        ? { color: `#${block.color.toString(16).padStart(6, "0")}`, fill: "#ffffff", opacity: 1, font_size: block.size, font_name: pdfFontName(block.font, block.flags || 0), align: paragraphAlignment(parts) }
        : { color: "#e8b400", fill: activeTool === "redaction" ? "#000000" : "#fff38a", opacity: activeTool === "highlight" ? 0.45 : 1, font_size: block.size, font_name: "helv" },
    });
  }

  function startDrag(event: ReactPointerEvent<HTMLDivElement>, object: PdfEditorObject) {
    if (object.locked || activeTool !== "select") return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    const selection = event.shiftKey
      ? (selectedIds.includes(object.id) ? selectedIds.filter((id) => id !== object.id) : [...selectedIds, object.id])
      : (selectedIds.includes(object.id) ? selectedIds : [object.id]);
    const effectiveSelection = selection.length ? selection : [object.id];
    setSelectedIds(effectiveSelection);
    dragState.current = {
      id: object.id,
      startX: event.clientX,
      startY: event.clientY,
      bounds: Object.fromEntries(document.objects.filter((item) => effectiveSelection.includes(item.id)).map((item) => [item.id, { ...item.bounds }])),
      mode: "move",
    };
  }

  function startResize(event: ReactPointerEvent<HTMLSpanElement>, object: PdfEditorObject) {
    if (object.locked || activeTool !== "select") return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setSelectedIds([object.id]);
    dragState.current = { id: object.id, startX: event.clientX, startY: event.clientY, bounds: { [object.id]: { ...object.bounds } }, mode: "resize" };
  }

  function dragObject(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragState.current;
    if (!drag) return;
    const deltaX = (event.clientX - drag.startX) / zoom;
    const deltaY = (event.clientY - drag.startY) / zoom;
    const nextBounds = Object.fromEntries(Object.entries(drag.bounds).map(([id, bounds]) => [id, drag.mode === "resize"
      ? { ...bounds, width: Math.max(8, bounds.width + deltaX), height: Math.max(8, bounds.height + deltaY) }
      : { ...bounds, x: bounds.x + deltaX, y: bounds.y + deltaY }]));
    setDraftBounds(nextBounds);
  }

  function finishDrag() {
    const drag = dragState.current;
    if (!drag) return;
    const changes = Object.fromEntries(Object.entries(draftBounds).map(([id, bounds]) => [id, { bounds }]));
    if (Object.keys(changes).length) dispatch({ type: "mutate", mutation: { type: "update-objects", changes } });
    dragState.current = null;
    setDraftBounds({});
  }

  function updateSelected(changes: Partial<PdfEditorObject>) {
    if (!selectedObject) return;
    dispatch({ type: "mutate", mutation: { type: "update-object", id: selectedObject.id, changes } });
  }

  function alignSelection(mode: "left" | "center" | "right") {
    const objects = document.objects.filter((item) => selectedIds.includes(item.id) && item.page_id === activePageId && !item.locked);
    if (objects.length < 2) return;
    const left = Math.min(...objects.map((item) => item.bounds.x));
    const right = Math.max(...objects.map((item) => item.bounds.x + item.bounds.width));
    const center = (left + right) / 2;
    const changes = Object.fromEntries(objects.map((item) => [item.id, { bounds: {
      ...item.bounds,
      x: mode === "left" ? left : mode === "right" ? right - item.bounds.width : center - item.bounds.width / 2,
    } }]));
    dispatch({ type: "mutate", mutation: { type: "update-objects", changes } });
  }

  function moveSelectionLayer(direction: -1 | 1) {
    const changes = Object.fromEntries(document.objects.filter((item) => selectedIds.includes(item.id)).map((item) => [item.id, {
      z_index: Math.max(0, item.z_index + direction),
    }]));
    if (Object.keys(changes).length) dispatch({ type: "mutate", mutation: { type: "update-objects", changes } });
  }

  function selectPage(event: ReactMouseEvent, pageId: string) {
    const additive = event.shiftKey || event.ctrlKey || event.metaKey;
    const next = additive
      ? (selectedPageIds.includes(pageId) ? selectedPageIds.filter((id) => id !== pageId) : [...selectedPageIds, pageId])
      : [pageId];
    setSelectedPageIds(next.length ? next : [pageId]);
    setActivePageId(pageId);
    setSelectedIds([]);
  }

  function rotateSelectedPages() {
    document.pages.filter((page) => selectedPageIds.includes(page.id)).forEach((page) => dispatch({
      type: "mutate", mutation: { type: "update-page", id: page.id, changes: { rotation: (page.rotation + 90) % 360 } },
    }));
  }

  function duplicateSelectedPages() {
    document.pages.filter((page) => selectedPageIds.includes(page.id)).forEach((page) => dispatch({
      type: "mutate", mutation: { type: "duplicate-page", id: page.id, newId: uniqueId("copy") },
    }));
  }

  function deleteSelectedPages() {
    const ids = selectedPageIds.length ? selectedPageIds : [activePageId];
    if (ids.length >= document.pages.length) return;
    dispatch({ type: "mutate", mutation: { type: "remove-pages", ids } });
    const fallback = document.pages.find((page) => !ids.includes(page.id));
    if (fallback) {
      setActivePageId(fallback.id);
      setSelectedPageIds([fallback.id]);
    }
  }

  async function importPdfPages() {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    if (typeof selected !== "string") return;
    const authorized = await authorizePdfPath(selected);
    const response = await requestBridge("inspect_pdf", { input_file: authorized });
    if (!response.ok || !response.document) { setError(String(response.reason || "Could not inspect PDF")); return; }
    const imported = response.document as unknown as PdfInspection;
    imported.pages.forEach((page) => dispatch({ type: "mutate", mutation: { type: "add-page", page: { ...page, id: uniqueId("imported"), kind: "source", source_path: authorized } } }));
  }

  async function addImagePage() {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "Images", extensions: ["png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"] }] });
    if (typeof selected !== "string") return;
    dispatch({ type: "mutate", mutation: { type: "add-page", page: { id: uniqueId("image-page"), kind: "image", asset_path: selected, width: 595, height: 842, rotation: 0 } } });
  }

  async function chooseCertificate() {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "PKCS#12", extensions: ["p12", "pfx"] }] });
    if (typeof selected === "string") setCertificatePath(selected);
  }

  async function extractSelectedPages() {
    if (!inspection || exporting) return;
    const pageIds = selectedPageIds.length ? selectedPageIds : [activePageId];
    const pages = document.pages.filter((page) => pageIds.includes(page.id));
    if (!pages.length) return;
    const selected = await save({ defaultPath: `${inspection.name.replace(/\.pdf$/i, "")}-paginas.pdf`, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    if (!selected) return;
    const subset: PdfEditorDocument = {
      pages,
      objects: document.objects.filter((item) => pageIds.includes(item.page_id)),
      document_operations: document.document_operations,
    };
    const id = createRequestId("extract_pdf_pages");
    activeExportId.current = id;
    activeExportPurpose.current = "extract";
    setExporting(true);
    setExportProgress(0);
    setError(null);
    try {
      const accepted = await startEditorExport(id, inspection.path, selected, toManifest(inspection, subset, { optimize, flattenForms: false, flattenAnnotations: false, postActions: [] }), password);
      if (!accepted.ok) throw new Error(String(accepted.reason || "Could not extract pages"));
    } catch (reason) {
      setExporting(false);
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  async function exportPdf() {
    if (!inspection || exporting) return;
    const selected = await save({ defaultPath: `${inspection.name.replace(/\.pdf$/i, "")}-editado.pdf`, filters: [{ name: "PDF", extensions: ["pdf"] }] });
    if (!selected) return;
    if (signEnabled && !certificatePath) { setError(language === "es" ? "Selecciona un certificado P12/PFX." : "Select a P12/PFX certificate."); return; }
    const id = createRequestId("export_pdf_session");
    activeExportId.current = id;
    activeExportPurpose.current = "document";
    setExporting(true);
    setExportProgress(0);
    setError(null);
    const signature = signEnabled ? {
      enabled: true,
      certificate_path: certificatePath,
      password: certificatePassword,
      tsa_url: tsaUrl,
      visible: visibleSignature,
      field_name: `EverendSignature${Date.now()}`,
      box: document.objects.find((item) => item.type === "signature_visual" && item.page_id === activePageId)?.bounds
        ?? { x: 36, y: Math.max(36, activePage.height - 90), width: 180, height: 54 },
      page_index: Math.max(0, document.pages.findIndex((page) => page.id === activePageId)),
      reason: "Firmado con Everend Utensils",
    } : undefined;
    try {
      const accepted = await startEditorExport(id, inspection.path, selected, toManifest(inspection, document, { optimize, flattenForms, flattenAnnotations, postActions, allowFontFallback }), password, signature);
      if (!accepted.ok) throw new Error(String(accepted.reason || "Could not start export"));
    } catch (reason) {
      setExporting(false);
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  const toolbar = useMemo(() => [
    ["select", MousePointer2, c.select], ["text", Type, c.text], ["edit_text", TextCursorInput, c.edit],
    ["image", Image, c.image], ["signature_visual", PenLine, c.signature], ["ink", PenLine, c.ink],
    ["highlight", Highlighter, c.highlight], ["underline", Underline, c.underline], ["strikeout", Strikethrough, c.strikeout],
    ["redaction", BoxSelect, c.redact], ["note", MessageSquare, c.note], ["link", Link, c.link],
    ["stamp", Stamp, c.stamp], ["form_field", FormInput, c.form],
  ] as const, [c]);

  if (passwordNeeded) return <section className="pdf-editor-shell pdf-editor-gate"><FileSignature size={38} /><h2>{c.password}</h2><p>{c.passwordHint}</p><input type="password" value={password} onChange={(event) => setPassword(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") submitPassword(); }} autoFocus /><button className="primary-button" onClick={submitPassword}>{c.open}</button>{error && <p className="pdf-editor-error">{error}</p>}</section>;
  if (loading || !inspection || !pdfDocument || !activePage) return <section className="pdf-editor-shell pdf-editor-gate"><div className="editor-spinner" /><h2>{c.loading}</h2>{error && <p className="pdf-editor-error">{error}</p>}<button className="secondary-button" onClick={closeEditor}>{c.back}</button></section>;

  const sourcePageIndex = activePage.source_path === inspection.path ? activePage.source_index : undefined;
  const fontSource = activePage.kind === "source" && activePage.source_index !== undefined
    ? { path: activePage.source_path || inspection.path, pageIndex: activePage.source_index, password: activePage.source_path === inspection.path ? passwordRef.current : "", cacheKey: `${activePage.source_path || inspection.path}|${inspection.fingerprint}` }
    : undefined;
  return <section className="pdf-editor-shell">
    <header className="pdf-editor-header">
      <div className="editor-document-title"><button className="icon-button" onClick={closeEditor} title={c.back}><ArrowLeft size={18} /></button><FileSignature size={21} /><span><strong>{c.title}</strong><small>{fileName(inspection.path)}{isDirty ? " *" : ""}</small></span></div>
      <div className="editor-header-actions"><div className="editor-history"><button className="icon-button" onClick={() => dispatch({ type: "undo" })} disabled={!history.past.length} title={c.undo}><Undo2 size={17} /></button><button className="icon-button" onClick={() => dispatch({ type: "redo" })} disabled={!history.future.length} title={c.redo}><Redo2 size={17} /></button></div><div className="editor-save-actions">{outputPath && <button className="secondary-button compact" onClick={() => void openPath(outputPath)}><Download size={16} />{c.exported}</button>}<button className="secondary-button compact" onClick={saveLocalProgress} title="Ctrl+S"><Save size={17} />{isDirty ? c.saveProgress : c.progressSaved}</button><button className="primary-button compact" onClick={() => setExportOpen(true)}><Save size={17} />{c.saveAs}</button></div></div>
    </header>
    {(hasExistingSignatures || inspection.has_xfa) && <div className="editor-warning">{hasExistingSignatures ? c.signedWarning : c.xfaWarning}</div>}
    {(activeTool === "select" || activeTool === "edit_text") && <div className="editor-text-hint">{language === "es" ? "Haz clic en cualquier línea del párrafo para editarlo completo." : "Click any line in a paragraph to edit the whole paragraph."}</div>}
    {error && <div className="editor-error-banner"><span>{error}</span><button onClick={() => setError(null)}>×</button></div>}
    <nav className="pdf-editor-toolbar" aria-label="PDF tools">
      {toolbar.map(([id, Icon, title]) => <button key={id} className={activeTool === id ? "active" : ""} onClick={() => { if (id === "image" || id === "signature_visual") void addImage(id); else setActiveTool(id); }} title={title}><Icon size={18} /><span>{title}</span></button>)}
      <div className="shape-picker"><button className={activeTool === "shape" ? "active" : ""} onClick={() => setActiveTool("shape")}><Square size={18} /><span>{shapeKind === "ellipse" ? c.ellipse : shapeKind === "line" ? c.line : shapeKind === "arrow" ? c.arrow : c.rectangle}</span></button><select aria-label="Shape" value={shapeKind} onChange={(event) => { setShapeKind(event.target.value); setActiveTool("shape"); }}><option value="rectangle">□</option><option value="ellipse">○</option><option value="line">／</option><option value="arrow">→</option></select></div>
    </nav>
    <div className="pdf-editor-grid">
      <aside className="page-sidebar">
        <div className="panel-heading"><strong>{c.pages}</strong><span>{selectedPageIds.length > 1 ? `${selectedPageIds.length}/${document.pages.length}` : document.pages.length}</span></div>
        <div className="page-actions"><button onClick={() => dispatch({ type: "mutate", mutation: { type: "add-page", page: { id: uniqueId("blank"), kind: "blank", width: 595, height: 842, rotation: 0 } } })} title={c.blank}><FilePlus2 size={16} /></button><button onClick={() => void importPdfPages()} title={c.importPdf}><ListPlus size={16} /></button><button onClick={() => void addImagePage()} title={c.imagePage}><FileImage size={16} /></button><button onClick={() => void extractSelectedPages()} title={c.extractPages}><Scissors size={16} /></button></div>
        <div className="thumbnail-list">{document.pages.map((page, index) => <button key={page.id} draggable onDragStart={(event) => event.dataTransfer.setData("text/page-id", page.id)} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); dispatch({ type: "mutate", mutation: { type: "reorder-page", id: event.dataTransfer.getData("text/page-id"), targetIndex: index } }); }} className={`page-thumbnail ${activePageId === page.id ? "active" : ""} ${selectedPageIds.includes(page.id) ? "selected" : ""}`} onClick={(event) => selectPage(event, page.id)}>{page.source_path === inspection.path && page.source_index !== undefined ? <PDFCanvas document={pdfDocument} pageIndex={page.source_index} scale={0.16} /> : <div className="page-placeholder"><FileImage size={24} /></div>}<span>{index + 1}</span></button>)}</div>
        <div className="page-manage"><button title={c.rotate} onClick={rotateSelectedPages}><RotateCw size={16} /></button><button title={c.duplicate} onClick={duplicateSelectedPages}><Copy size={16} /></button><button title={c.delete} onClick={deleteSelectedPages}><Trash2 size={16} /></button></div>
      </aside>
      <main ref={workspaceRef} className="pdf-page-workspace" aria-label={activeTool === "select" || activeTool === "edit_text" ? (language === "es" ? "Haz clic en cualquier línea de un párrafo para editarlo completo" : "Click any line in a paragraph to edit the whole paragraph") : undefined}>
        <div className="page-stage" style={{ width: activePage.width * zoom, height: activePage.height * zoom, transform: `rotate(${activePage.rotation}deg)` }}>
          {sourcePageIndex !== undefined ? <PDFCanvas document={pdfDocument} pageIndex={sourcePageIndex} scale={zoom} rotation={0} /> : <div className="imported-page-preview"><FileImage size={42} /><span>{activePage.kind === "blank" ? c.blank : c.imagePage}</span></div>}
          <div className={`editor-overlay tool-${activeTool}`} onPointerDown={handlePagePointerDown} onPointerMove={handlePagePointerMove} onPointerUp={handlePagePointerUp}>
            {paragraphRegions.map(({ id, bounds, block }) => <Fragment key={`paragraph-${id}`}>
              <div className={`content-hover-highlight ${hoveredParagraphId === id ? "visible" : ""}`} style={{ left: bounds.x * zoom, top: bounds.y * zoom, width: bounds.width * zoom, height: bounds.height * zoom }} />
              <button type="button" className="text-hit-area" aria-label={language === "es" ? "Seleccionar párrafo para editar" : "Select paragraph to edit"} style={{ left: bounds.x * zoom, top: bounds.y * zoom, width: bounds.width * zoom, height: bounds.height * zoom }} onPointerEnter={() => setHoveredParagraphId(id)} onPointerLeave={() => setHoveredParagraphId(null)} onClick={(event) => { if (activeTool === "select" || ["edit_text", "highlight", "underline", "strikeout", "redaction"].includes(activeTool)) { event.preventDefault(); event.stopPropagation(); editClickPoint.current = { x: event.clientX, y: event.clientY }; chooseTextBlock(activePage, block, true); } }} title={activeTool === "edit_text" || activeTool === "select" ? block.text : undefined} />
            </Fragment>)}
            {activePage.image_blocks?.map((imageBlock) => <Fragment key={imageBlock.id}><div className={`content-hover-highlight image-hover-highlight ${hoveredImageId === imageBlock.id ? "visible" : ""}`} style={{ left: imageBlock.bounds.x * zoom, top: imageBlock.bounds.y * zoom, width: imageBlock.bounds.width * zoom, height: imageBlock.bounds.height * zoom }} /><button className="image-hit-area" aria-label="PDF image" style={{ left: imageBlock.bounds.x * zoom, top: imageBlock.bounds.y * zoom, width: imageBlock.bounds.width * zoom, height: imageBlock.bounds.height * zoom }} onPointerEnter={() => setHoveredImageId(imageBlock.id)} onPointerLeave={() => setHoveredImageId(null)} /></Fragment>)}
            {document.objects.filter((item) => item.page_id === activePage.id && item.type === "edit_text" && (item.payload.text !== item.payload.original_text || editingTextId === item.id)).flatMap((item) => ((item.payload.original_bounds as PdfBounds[] | undefined) || []).map((bounds, index) => <div key={`${item.id}-mask-${index}`} className="edit-text-mask" style={{ left: bounds.x * zoom, top: bounds.y * zoom, width: bounds.width * zoom, height: bounds.height * zoom }} />))}
            {document.objects.filter((item) => item.page_id === activePage.id).map((item) => { const bounds = draftBounds[item.id] || item.bounds; return <div key={item.id} className={`editor-object object-${item.type} ${selectedIds.includes(item.id) ? "selected" : ""} ${item.locked ? "locked" : ""}`} style={{ left: bounds.x * zoom, top: bounds.y * zoom, width: bounds.width * zoom, height: bounds.height * zoom, opacity: item.style.opacity ?? 1, color: item.style.color, background: item.type === "redaction" ? item.style.fill : item.type === "highlight" ? item.style.fill : undefined, borderColor: item.style.color, transform: `rotate(${item.rotation}deg)` }} onPointerDown={(event) => { if (item.type === "edit_text" && !item.locked && (activeTool === "select" || activeTool === "edit_text")) { event.stopPropagation(); editClickPoint.current = { x: event.clientX, y: event.clientY }; setSelectedIds([item.id]); setEditingTextId(item.id); } else startDrag(event, item); }} onPointerMove={dragObject} onPointerUp={finishDrag}>{item.type === "edit_text" && editingTextId === item.id ? <RichTextEditor key={item.id} object={item} zoom={zoom} initialPoint={editClickPoint.current} fontSource={fontSource} label={language === "es" ? "Editar párrafo" : "Edit paragraph"} onChange={(text, runs) => dispatch({ type: "mutate", mutation: { type: "update-object", id: item.id, changes: { payload: { ...item.payload, text, runs } } } })} onBlur={() => setEditingTextId((current) => current === item.id ? null : current)} /> : item.type === "edit_text" && item.payload.text !== item.payload.original_text && Array.isArray(item.payload.runs) && item.payload.runs.map((run: { text?: string }) => run.text || "").join("") === String(item.payload.text || "") ? <RichTextPreview runs={item.payload.runs} zoom={zoom} align={item.style.align} fontSource={fontSource} /> : item.type === "text" || (item.type === "edit_text" && item.payload.text !== item.payload.original_text) || item.type === "stamp" ? <span style={item.type === "edit_text" ? previewTextStyle(item, zoom) : { fontSize: (item.style.font_size || 14) * zoom }}>{String(item.payload.text || "")}</span> : item.type === "image" || item.type === "signature_visual" ? <FileImage size={26} /> : item.type === "note" ? <MessageSquare size={20} /> : item.type === "form_field" ? <span className="form-preview">{String(item.payload.name || "Field")}</span> : item.type === "shape" ? <span className={`shape-preview ${String(item.payload.shape)}`} /> : null}{selectedIds.includes(item.id) && editingTextId !== item.id && <span className="resize-handle" onPointerDown={(event) => startResize(event, item)} onPointerMove={dragObject} onPointerUp={finishDrag} />}</div>; })}
            {draftInk.length > 1 && <svg className="draft-ink"><polyline points={draftInk.map(([x, y]) => `${x * zoom},${y * zoom}`).join(" ")} fill="none" stroke="#172033" strokeWidth="2" /></svg>}
          </div>
        </div>
      </main>
      <aside className="properties-sidebar"><div className="panel-heading"><strong>{selectedObject ? `${c.properties}${selectedIds.length > 1 ? ` (${selectedIds.length})` : ""}` : c.overview}</strong>{selectedObject && <div className="object-arrange-actions"><button className="icon-button" onClick={() => alignSelection("left")} disabled={selectedIds.length < 2} title="Align left"><AlignLeft size={15} /></button><button className="icon-button" onClick={() => alignSelection("center")} disabled={selectedIds.length < 2} title="Align center"><AlignCenter size={15} /></button><button className="icon-button" onClick={() => alignSelection("right")} disabled={selectedIds.length < 2} title="Align right"><AlignRight size={15} /></button><button className="icon-button" onClick={() => moveSelectionLayer(-1)} title="Send backward"><ArrowDown size={15} /></button><button className="icon-button" onClick={() => moveSelectionLayer(1)} title="Bring forward"><ArrowUp size={15} /></button><button className="icon-button" onClick={() => updateSelected({ locked: !selectedObject.locked })}>{selectedObject.locked ? <Lock size={15} /> : <Unlock size={15} />}</button></div>}</div>{selectedObject ? <ObjectProperties object={selectedObject} onChange={updateSelected} onDelete={() => { dispatch({ type: "mutate", mutation: { type: "remove-objects", ids: selectedIds } }); setSelectedIds([]); }} labels={c} /> : <DocumentOverview inspection={inspection} labels={c} />}</aside>
    </div>
    <footer className="pdf-editor-status"><span>{exporting ? `${language === "es" ? "Procesando" : "Processing"} ${exportProgress}%` : `${document.pages.findIndex((page) => page.id === activePage.id) + 1} / ${document.pages.length}`}</span><div><button onClick={() => setZoom((value) => Math.max(0.35, value - 0.1))}><ZoomOut size={16} /></button><span>{Math.round(zoom * 100)}%</span><button onClick={() => setZoom((value) => Math.min(2.5, value + 0.1))}><ZoomIn size={16} /></button></div></footer>
    {exportOpen && <div className="editor-modal-backdrop"><section className="editor-export-modal" role="dialog" aria-modal="true" aria-labelledby="pdf-export-title">
      <h2 id="pdf-export-title">{c.saveAs}</h2>
      <p className="export-modal-description">{c.exportDescription}</p>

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
          <label className="export-check"><input type="checkbox" checked={allowFontFallback} onChange={(event) => setAllowFontFallback(event.target.checked)} /><span><strong>{language === "es" ? "Permitir fuente alternativa" : "Allow substitute font"}</strong><small>{language === "es" ? "Usar una fuente similar si la original no contiene los caracteres editados." : "Use a similar font if the original cannot represent the edited characters."}</small></span></label>
          <label className="export-check"><input type="checkbox" checked={flattenForms} onChange={(event) => setFlattenForms(event.target.checked)} /><span><strong>{c.flattenForms}</strong><small>{c.flattenFormsDescription}</small></span></label>
        </div>
      </section>

      <section className="export-section">
        <div className="export-section-heading"><strong>{c.additionalOutputs}</strong><small>{c.additionalOutputsDescription}</small></div>
        <div className="post-action-grid">
          {([['images', language === 'es' ? 'Paginas como imagenes' : 'Pages as images'], ['word', 'Word (.docx)'], ['text', language === 'es' ? 'Texto extraido' : 'Extracted text'], ['embedded_images', language === 'es' ? 'Imagenes incrustadas' : 'Embedded images']] as const).map(([action, label]) => <label className="export-check" key={action}><input type="checkbox" checked={postActions.includes(action)} onChange={(event) => setPostActions((current) => event.target.checked ? [...current, action] : current.filter((item) => item !== action))} /><span>{label}</span></label>)}
        </div>
      </section>

      <section className="export-section">
        <div className="export-section-heading"><strong>{c.digitalSign}</strong><small>{c.signatureDescription}</small></div>
        <label className="export-check"><input type="checkbox" checked={signEnabled} onChange={(event) => setSignEnabled(event.target.checked)} /><span><strong>{c.enableSignature}</strong></span></label>
        {signEnabled && <div className="signature-options"><button className="secondary-button" onClick={() => void chooseCertificate()}><FileSignature size={16} />{certificatePath ? fileName(certificatePath) : c.certificate}</button><label>{c.certificatePassword}<input type="password" value={certificatePassword} onChange={(event) => setCertificatePassword(event.target.value)} autoComplete="off" /></label><label>{c.tsa}<input type="url" value={tsaUrl} onChange={(event) => setTsaUrl(event.target.value)} placeholder="https://tsa.example.com" /></label><label><input type="checkbox" checked={visibleSignature} onChange={(event) => setVisibleSignature(event.target.checked)} />{c.visibleSignature}</label></div>}
      </section>

      {error && <div className="editor-error-banner" role="alert">{error}</div>}
      {exporting && <div className="editor-export-progress"><span style={{ width: `${exportProgress}%` }} /></div>}
      <div className="modal-actions"><button className="secondary-button" onClick={() => { if (exporting && activeExportId.current) void cancelOperation(activeExportId.current); else setExportOpen(false); }}>{c.cancel}</button><button className="primary-button" disabled={exporting} onClick={() => void exportPdf()}><Save size={16} />{c.export}</button></div>
    </section></div>}
  </section>;
}

function NumberInput({ value, onChange }: { value: number; onChange: (value: number) => void }) { return <input type="number" value={Math.round(value * 100) / 100} onChange={(event) => onChange(Number(event.target.value))} />; }

function ObjectProperties({ object, onChange, onDelete, labels: c }: { object: PdfEditorObject; onChange: (changes: Partial<PdfEditorObject>) => void; onDelete: () => void; labels: typeof labels.en }) {
  const updateBounds = (key: keyof PdfBounds, value: number) => onChange({ bounds: { ...object.bounds, [key]: value } });
  const updateStyle = (changes: Partial<PdfEditorObject["style"]>) => onChange({ style: { ...object.style, ...changes } });
  const updatePayload = (changes: Record<string, unknown>) => onChange({ payload: { ...object.payload, ...changes } });
  return <div className="property-form">
    <span className="property-type">{object.type.replace("_", " ")}</span>
    <div className="property-grid">
      <label>X<NumberInput value={object.bounds.x} onChange={(value) => updateBounds("x", value)} /></label>
      <label>Y<NumberInput value={object.bounds.y} onChange={(value) => updateBounds("y", value)} /></label>
      <label>W<NumberInput value={object.bounds.width} onChange={(value) => updateBounds("width", Math.max(1, value))} /></label>
      <label>H<NumberInput value={object.bounds.height} onChange={(value) => updateBounds("height", Math.max(1, value))} /></label>
      <label>Rotation<NumberInput value={object.rotation} onChange={(value) => onChange({ rotation: ((value % 360) + 360) % 360 })} /></label>
      <label>Layer<NumberInput value={object.z_index} onChange={(value) => onChange({ z_index: Math.max(0, Math.round(value)) })} /></label>
    </div>
    {["text", "stamp", "note"].includes(object.type) && <label>Text<textarea value={String(object.payload.text || "")} onChange={(event) => updatePayload({ text: event.target.value })} /></label>}
    {object.type === "link" && <label>URL<input value={String(object.payload.url || "")} onChange={(event) => updatePayload({ url: event.target.value })} /></label>}
    {object.type === "form_field" && <>
      <label>Type<select value={String(object.payload.field_type || "text")} onChange={(event) => updatePayload({ field_type: event.target.value })}><option value="text">Text</option><option value="multiline">Multiline</option><option value="checkbox">Checkbox</option><option value="radio">Radio</option><option value="combo">Combo</option><option value="list">List</option><option value="signature">Signature</option></select></label>
      <label>Name<input value={String(object.payload.name || "")} onChange={(event) => updatePayload({ name: event.target.value })} /></label>
      <label>Help<input value={String(object.payload.help || "")} onChange={(event) => updatePayload({ help: event.target.value })} /></label>
      <label>Value<input value={String(object.payload.value || "")} onChange={(event) => updatePayload({ value: event.target.value })} /></label>
      <label>Options<input value={Array.isArray(object.payload.options) ? object.payload.options.join(", ") : ""} onChange={(event) => updatePayload({ options: event.target.value.split(",").map((value) => value.trim()).filter(Boolean) })} /></label>
      <label><input type="checkbox" checked={Boolean(object.payload.required)} onChange={(event) => updatePayload({ required: event.target.checked })} />Required</label>
      <label><input type="checkbox" checked={Boolean(object.payload.read_only)} onChange={(event) => updatePayload({ read_only: event.target.checked })} />Read only</label>
    </>}
    {["text", "edit_text", "stamp"].includes(object.type) && <>
      <label>Font size<NumberInput value={object.style.font_size || 14} onChange={(value) => updateStyle({ font_size: value })} /></label>
      <label>Alignment<select value={object.style.align || "left"} onChange={(event) => updateStyle({ align: event.target.value as "left" | "center" | "right" | "justify" })}><option value="left">Left</option><option value="center">Center</option><option value="right">Right</option><option value="justify">Justify</option></select></label>
    </>}
    <label>Color<input type="color" value={object.style.color || "#172033"} onChange={(event) => updateStyle({ color: event.target.value })} /></label>
    <label>Opacity<input type="range" min="0.1" max="1" step="0.05" value={object.style.opacity ?? 1} onChange={(event) => updateStyle({ opacity: Number(event.target.value) })} /></label>
    <button className="danger-property" onClick={onDelete}><Trash2 size={15} />{c.delete}</button>
  </div>;
}

function DocumentOverview({ inspection, labels: c }: { inspection: PdfInspection; labels: typeof labels.en }) {
  const metadata = inspection.metadata || {};
  const formatBytes = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };
  const metadataEntries = [
    ["Title", metadata.title],
    ["Author", metadata.author],
    ["Subject", metadata.subject],
  ].filter(([, value]) => value);
  return <div className="document-overview">
    <div className="overview-intro"><strong>{inspection.name}</strong><p>{c.overviewDescription}</p></div>
    <div className="overview-stat-grid">
      <div className="overview-stat"><strong>{inspection.page_count}</strong><span>{c.pages}</span></div>
      <div className="overview-stat"><strong>{inspection.image_count}</strong><span>{c.images}</span></div>
      <div className="overview-stat"><strong>{inspection.text_block_count}</strong><span>{c.textElements}</span></div>
    </div>
    <section className="overview-section"><div className="overview-section-heading"><strong>{c.fonts}</strong><small>{inspection.fonts.length}</small></div>{inspection.fonts.length ? <div className="font-list">{inspection.fonts.map((font) => <span className="font-chip" key={font}>{font}</span>)}</div> : <p className="overview-empty">{c.noFonts}</p>}</section>
    <section className="overview-section"><div className="overview-section-heading"><strong>{c.metadata}</strong><small>{formatBytes(inspection.size)}</small></div>{metadataEntries.length ? <dl className="overview-metadata">{metadataEntries.map(([key, value]) => <div key={key}><dt>{key}</dt><dd title={String(value)}>{String(value)}</dd></div>)}</dl> : <p className="overview-empty">—</p>}</section>
    {inspection.image_count === 0 && <p className="overview-empty overview-empty-note">{c.noImages}</p>}
  </div>;
}
