import { useEffect, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { FileImage } from "lucide-react";
import { authorizePdfPath, readPdfBytes, requestBridge } from "../bridge";
import { releaseDrawings } from "./drawings";
import { PDFCanvas } from "./PDFCanvas";
import type { PdfBounds, PdfPageDescriptor } from "./types";

const importedDocuments = new Map<string, Promise<PDFDocumentProxy>>();
type ImagePreview = { data_uri: string; width: number; height: number };
const imagePreviews = new Map<string, Promise<ImagePreview>>();

export function loadImportedPdf(path: string) {
  let pending = importedDocuments.get(path);
  if (!pending) {
    pending = (async () => {
      const authorized = await authorizePdfPath(path);
      const [pdfjs, bytes] = await Promise.all([import("pdfjs-dist"), readPdfBytes(authorized)]);
      return pdfjs.getDocument({ data: bytes }).promise;
    })();
    importedDocuments.set(path, pending);
    pending.catch(() => importedDocuments.delete(path));
  }
  return pending;
}

function loadImagePreview(path: string) {
  let pending = imagePreviews.get(path);
  if (!pending) {
    pending = requestBridge("preview_image", { input_file: path }).then((response) => {
      if (!response.ok || !response.preview?.data_uri) throw new Error(String(response.reason || "preview_image"));
      return response.preview as ImagePreview;
    });
    imagePreviews.set(path, pending);
    pending.catch(() => imagePreviews.delete(path));
  }
  return pending;
}

/** Dimensions as the bridge reports them, which is enough to know the proportions. */
export async function imageSize(path: string) {
  const { width, height } = await loadImagePreview(path);
  if (!(width > 0 && height > 0)) throw new Error("preview_image");
  return { width, height };
}

/** Undefined until the file has been read. */
export function useImageSize(path: string) {
  const [size, setSize] = useState<{ path: string; width: number; height: number } | null>(null);
  useEffect(() => {
    if (!path) return;
    let active = true;
    imageSize(path).then((value) => { if (active) setSize({ path, ...value }); }).catch(() => { /* The picture itself shows that the file is missing. */ });
    return () => { active = false; };
  }, [path]);
  return size?.path === path ? size : undefined;
}

/** Files can change on disk between sessions, so nothing outlives the editor that loaded it. */
export function releaseSources() {
  importedDocuments.forEach((pending) => { void pending.then((document) => document.loadingTask.destroy()).catch(() => {}); });
  importedDocuments.clear();
  imagePreviews.clear();
  releaseDrawings();
}

/** The open document is reused; pages imported from other PDFs load theirs once per path. */
export function usePageDocument(page: PdfPageDescriptor | undefined, mainPath: string, mainDocument: PDFDocumentProxy | null) {
  const path = page?.kind === "source" && page.source_index !== undefined ? page.source_path || mainPath : undefined;
  const [imported, setImported] = useState<{ path: string; document: PDFDocumentProxy } | null>(null);
  useEffect(() => {
    if (!path || path === mainPath) return;
    let active = true;
    loadImportedPdf(path).then((document) => { if (active) setImported({ path, document }); }).catch((error) => console.error(error));
    return () => { active = false; };
  }, [mainPath, path]);
  if (!path) return null;
  return path === mainPath ? mainDocument : imported?.path === path ? imported.document : null;
}

export function AssetImage({ path, fit = "fit" }: { path: string; fit?: "fit" | "fill" | "stretch" }) {
  const [source, setSource] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    setSource(null);
    loadImagePreview(path).then((value) => { if (active) setSource(value.data_uri); }).catch(() => { /* The icon stays when the file is missing. */ });
    return () => { active = false; };
  }, [path]);
  return source ? <img className="asset-image" src={source} alt="" draggable={false} style={{ objectFit: fit === "fit" ? "contain" : fit === "fill" ? "cover" : "fill" }} /> : <span className="asset-image-pending"><FileImage size={26} /></span>;
}

export function PageView({ page, mainPath, mainDocument, scale, rotation = 0, hidden, eager, onRendered }: { onRendered?: () => void; page: PdfPageDescriptor; mainPath: string; mainDocument: PDFDocumentProxy; scale: number; rotation?: number; hidden?: string; eager?: boolean }) {
  const document = usePageDocument(page, mainPath, mainDocument);
  if (page.kind === "source" && document) return <PDFCanvas document={document} pageIndex={page.source_index || 0} scale={scale} rotation={rotation} hidden={hidden} eager={eager} onRendered={onRendered} />;
  const turned = rotation % 180 !== 0;
  return <div className="synthetic-page" style={{ width: (turned ? page.height : page.width) * scale, height: (turned ? page.width : page.height) * scale }}>
    {page.kind === "image" && page.asset_path && <div style={{ position: "absolute", left: "50%", top: "50%", width: page.width * scale, height: page.height * scale, transform: `translate(-50%, -50%) rotate(${rotation}deg)` }}><AssetImage path={page.asset_path} /></div>}
    {page.kind === "source" && <div className="editor-spinner" />}
  </div>;
}

/** Picture of a page area, used to show an existing image at its new position. */
export function PageRegion({ document, pageIndex, bounds }: { document: PDFDocumentProxy | null; pageIndex: number; bounds: PdfBounds }) {
  const [source, setSource] = useState<string | null>(null);
  useEffect(() => {
    if (!document) return;
    let active = true;
    void (async () => {
      const page = await document.getPage(pageIndex + 1);
      const scale = Math.min(2, 1600 / Math.max(bounds.width, bounds.height));
      const canvas = window.document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(bounds.width * scale));
      canvas.height = Math.max(1, Math.round(bounds.height * scale));
      const context = canvas.getContext("2d");
      if (!context) return;
      await page.render({ canvas, canvasContext: context, viewport: page.getViewport({ scale, rotation: 0 }), transform: [1, 0, 0, 1, -bounds.x * scale, -bounds.y * scale] }).promise;
      if (active) setSource(canvas.toDataURL("image/png"));
    })().catch((error) => console.error(error));
    return () => { active = false; };
  }, [bounds.height, bounds.width, bounds.x, bounds.y, document, pageIndex]);
  return source ? <img className="asset-image" src={source} alt="" draggable={false} /> : null;
}
