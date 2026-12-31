import { memo, useEffect, useRef, useState, type ReactNode } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

/** pdf.js AnnotationMode.ENABLE_STORAGE: annotations follow the state kept in the document's storage. */
const ANNOTATIONS_FROM_STORAGE = 3;
const hiddenIds = new WeakMap<PDFDocumentProxy, string[]>();

/** The storage belongs to the document, so it is updated right before each page is drawn. */
function hideAnnotations(document: PDFDocumentProxy, ids: string[]) {
  hiddenIds.get(document)?.forEach((id) => document.annotationStorage.remove(id));
  ids.forEach((id) => document.annotationStorage.setValue(id, { noView: true }));
  hiddenIds.set(document, ids);
}

type Props = {
  document: PDFDocumentProxy;
  pageIndex: number;
  scale: number;
  rotation?: number;
  className?: string;
  /** Object numbers of the annotations to leave out, separated by commas. */
  hidden?: string;
  /** Draw without waiting to be on screen, for pages that are only created when they are close. */
  eager?: boolean;
  children?: ReactNode;
  onSize?: (width: number, height: number) => void;
  onRendered?: () => void;
};

export const PDFCanvas = memo(function PDFCanvas({ document, pageIndex, scale, rotation = 0, className = "", hidden = "", eager = false, children, onSize, onRendered }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(eager);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || eager) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { rootMargin: "500px" });
    observer.observe(host);
    return () => observer.disconnect();
  }, [eager]);

  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    let renderTask: RenderTask | undefined;
    void document.getPage(pageIndex + 1).then((page) => {
      if (cancelled) return;
      const viewport = page.getViewport({ scale, rotation });
      const canvas = canvasRef.current;
      if (!canvas) return;
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(viewport.width * pixelRatio);
      canvas.height = Math.floor(viewport.height * pixelRatio);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;
      hostRef.current?.style.setProperty("--page-width", `${viewport.width}px`);
      hostRef.current?.style.setProperty("--page-height", `${viewport.height}px`);
      onSize?.(viewport.width, viewport.height);
      const context = canvas.getContext("2d", { alpha: false });
      if (!context) return;
      if (hidden) hideAnnotations(document, hidden.split(",").map((xref) => `${xref}R`));
      renderTask = page.render({ ...(hidden ? { annotationMode: ANNOTATIONS_FROM_STORAGE } : {}), canvas, canvasContext: context, viewport, transform: pixelRatio === 1 ? undefined : [pixelRatio, 0, 0, pixelRatio, 0, 0] });
      return renderTask.promise.then(() => { if (!cancelled) onRendered?.(); });
    }).catch((error) => {
      if (error?.name !== "RenderingCancelledException") console.error(error);
    });
    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [document, hidden, onRendered, onSize, pageIndex, rotation, scale, visible]);

  return <div ref={hostRef} className={`pdf-canvas-host ${className}`}><canvas ref={canvasRef} />{children}</div>;
});
