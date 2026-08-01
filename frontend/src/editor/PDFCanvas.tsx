import { memo, useEffect, useRef, useState, type ReactNode } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

type Props = {
  document: PDFDocumentProxy;
  pageIndex: number;
  scale: number;
  rotation?: number;
  className?: string;
  children?: ReactNode;
  onSize?: (width: number, height: number) => void;
};

export const PDFCanvas = memo(function PDFCanvas({ document, pageIndex, scale, rotation = 0, className = "", children, onSize }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { rootMargin: "500px" });
    observer.observe(host);
    return () => observer.disconnect();
  }, []);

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
      renderTask = page.render({ canvas, canvasContext: context, viewport, transform: pixelRatio === 1 ? undefined : [pixelRatio, 0, 0, pixelRatio, 0, 0] });
      return renderTask.promise;
    }).catch((error) => {
      if (error?.name !== "RenderingCancelledException") console.error(error);
    });
    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [document, onSize, pageIndex, rotation, scale, visible]);

  return <div ref={hostRef} className={`pdf-canvas-host ${className}`}><canvas ref={canvasRef} />{children}</div>;
});
