import type { PDFDocumentProxy } from "pdfjs-dist";
import { AssetImage, PageRegion, useImageSize } from "./sources";
import { boxCrop, croppedArea, fitOf, hasFile, imageBlock, pictureArea } from "./imageEdits";
import type { PdfBounds, PdfEditorObject, PdfPageDescriptor } from "./types";

/** An image inside its box, as the engine will place it: upright, flipped and cropped. */
export function ImageView({ item, bounds, zoom, page, pageDocument }: { item: PdfEditorObject; bounds: PdfBounds; zoom: number; page: PdfPageDescriptor; pageDocument: PDFDocumentProxy | null }) {
  const file = hasFile(item);
  const path = file ? String(item.payload.path || "") : "";
  const size = useImageSize(path && item.payload.crop ? path : "");
  const { flip_x: flipX, flip_y: flipY, crop } = item.payload;
  const angle = file ? -page.rotation : 0;
  const [width, height] = angle % 180 ? [bounds.height, bounds.width] : [bounds.width, bounds.height];
  const visible = crop ? croppedArea(pictureArea(item, bounds, page, size), boxCrop(item, page)) : null;
  const cut = (value: number) => `${Math.max(0, value) * zoom}px`;
  // The page below already has the opacity of the original.
  const original = imageBlock(item, page)?.opacity || 1;
  const opacity = item.type !== "edit_image" ? undefined : file ? Number(item.payload.opacity ?? original) : Math.min(1, Number(item.payload.opacity ?? original) / original);
  return <div className="image-view" style={{ opacity, clipPath: visible ? `inset(${cut(visible.y)} ${cut(bounds.width - visible.x - visible.width)} ${cut(bounds.height - visible.y - visible.height)} ${cut(visible.x)})` : undefined }}>
    <div className="image-view-content" style={{ width: width * zoom, height: height * zoom, transform: `translate(-50%, -50%) scale(${flipX ? -1 : 1}, ${flipY ? -1 : 1}) rotate(${angle}deg)` }}>
      {file ? <AssetImage path={path} fit={fitOf(item.payload)} /> : <PageRegion document={pageDocument} pageIndex={page.source_index || 0} bounds={item.payload.original_bounds as PdfBounds} />}
    </div>
  </div>;
}
