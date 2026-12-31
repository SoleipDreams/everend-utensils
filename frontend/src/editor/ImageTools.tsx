import { Check, Copy, Crop, FlipHorizontal2, FlipVertical2, RotateCcwSquare, RotateCwSquare } from "lucide-react";
import type { CropDraft } from "./ImageCropper";
import { blockedBy, changesAll, fitOf, flipImage, hasFile, imageBlock, inPlace, NO_CROP, readerSide, setSide, SIDES, turnImage, withBoxCrop, withFit, type Fit, type Sides } from "./imageEdits";
import type { EditorLabels } from "./labels";
import type { PdfEditorObject, PdfPageDescriptor } from "./types";

export function reasonText(code: string, c: EditorLabels) {
  const texts: Record<string, string> = { image_flat: c.blockedFlat, image_in_text: c.blockedInText, clipped_by_text: c.blockedLetters, page_code_damaged: c.blockedDamaged, container_mask: c.blockedMask };
  return texts[code] || code;
}

/** What can be done with the selected image, besides moving, replacing and deleting it. */
export function ImageTools({ item, page, crop, onChange, onStartCrop, onCrop, onApplyCrop, onCancelCrop, labels: c }: {
  item: PdfEditorObject; page: PdfPageDescriptor; crop: CropDraft | null; labels: EditorLabels;
  onChange: (changes: Partial<PdfEditorObject>, field?: string) => void; onStartCrop: () => void; onCrop: (sides: Sides) => void; onApplyCrop: () => void; onCancelCrop: () => void;
}) {
  if (crop) {
    const names = { left: c.cropLeft, top: c.cropTop, right: c.cropRight, bottom: c.cropBottom };
    return <fieldset className="image-tools"><legend>{c.imageCrop}</legend>
      <p className="property-hint">{(imageBlock(item, page)?.occurrences || 1) > 1 && !hasFile(item) && !changesAll(item) ? c.imageCropRepeated : c.imageCropNote}</p>
      <div className="property-grid">{SIDES.map((side) => {
        const inBox = readerSide(item, page, side);
        return <label key={side}>{names[side]}<input type="number" min={0} max={98} value={Math.round(crop.sides[inBox] * 100)} onChange={(event) => onCrop(setSide(crop.sides, inBox, Number(event.target.value) / 100))} /></label>;
      })}</div>
      <div className="property-actions"><button className="primary-button compact" onClick={onApplyCrop}><Check size={15} />{c.imageCropApply}</button><button className="secondary-button compact" onClick={onCancelCrop}>{c.cancel}</button></div>
    </fieldset>;
  }
  if (item.payload.action === "delete") return <RepeatedImage item={item} page={page} onChange={onChange} labels={c} />;
  const placing = blockedBy(item, page, "move");
  const slanted = Boolean(imageBlock(item, page)?.tilted);
  const cropping = blockedBy(item, page, "crop");
  const shading = blockedBy(item, page, "opacity");
  const file = hasFile(item);
  const opacity = Number((item.type === "edit_image" ? item.payload.opacity ?? imageBlock(item, page)?.opacity : item.style.opacity) ?? 1);
  const blocked = placing || cropping || shading;
  const fits: Array<[Fit, string]> = [["fit", c.fitWhole], ["fill", c.fitFill], ["stretch", c.fitStretch]];
  return <div className="image-tools">
    {!item.locked && item.type !== "signature_visual" && <p className="property-hint">{c.imageHint}</p>}
    <div className="property-actions" role="group" aria-label={c.image}>
      <button className="secondary-button compact" onClick={onStartCrop} disabled={Boolean(item.locked || cropping || slanted)}><Crop size={15} />{c.imageCrop}</button>
      {([[c.flipHorizontal, FlipHorizontal2, () => flipImage(item, page, "horizontal")], [c.flipVertical, FlipVertical2, () => flipImage(item, page, "vertical")],
        [c.turnLeft, RotateCcwSquare, () => turnImage(item, page, { rotation: item.rotation - 90 })], [c.turnRight, RotateCwSquare, () => turnImage(item, page, { rotation: item.rotation + 90 })]] as const).map(([title, Icon, change]) =>
        <button key={title} className="icon-button" title={title} aria-label={title} disabled={Boolean(item.locked || placing)} onClick={() => onChange(change())}><Icon size={17} /></button>)}
      {Boolean(item.payload.crop) && <button className="secondary-button compact" disabled={item.locked} onClick={() => onChange({ payload: withBoxCrop(item, page, NO_CROP) })}>{c.imageCropRemove}</button>}
    </div>
    {slanted && <p className="property-hint">{c.cropSlanted}</p>}
    {blocked && <p className="property-hint" role="note">{reasonText(blocked, c)}</p>}
    {file && <div className="property-toggles" role="group" aria-label={c.imageFit}>{fits.map(([fit, label]) => <button key={fit} aria-pressed={fitOf(item.payload) === fit} disabled={item.locked} onClick={() => onChange({ payload: withFit(item.payload, fit) })}>{label}</button>)}</div>}
    {file && fitOf(item.payload) === "fill" && <p className="property-hint">{c.fitFillNote}</p>}
    <label>{c.opacity}<input type="range" min="0.1" max="1" step="0.05" value={opacity} disabled={Boolean(item.locked || shading)} onChange={(event) => {
      const value = Number(event.target.value);
      onChange(item.type === "edit_image" ? { payload: { ...item.payload, opacity: value } } : { style: { ...item.style, opacity: value } }, "opacity");
    }} /></label>
    <RepeatedImage item={item} page={page} onChange={onChange} labels={c} />
  </div>;
}

function RepeatedImage({ item, page, onChange, labels: c }: { item: PdfEditorObject; page: PdfPageDescriptor; onChange: (changes: Partial<PdfEditorObject>) => void; labels: EditorLabels }) {
  const count = imageBlock(item, page)?.occurrences || 1;
  if (count < 2) return null;
  const all = changesAll(item);
  const { scope: _scope, ...payload } = item.payload;
  return <div className="image-repeated">
    <p className="property-hint">{(all ? c.imageRepeatedAll : c.imageRepeated).replace("{count}", String(count))}</p>
    <button className="secondary-button compact" disabled={item.locked || (!all && !inPlace(item))} onClick={() => onChange({ payload: all ? payload : { ...payload, scope: "all" } })}><Copy size={15} />{all ? c.changeOne : c.changeAll}</button>
    {!inPlace(item) && <p className="property-hint">{c.changeAllMoved}</p>}
  </div>;
}
