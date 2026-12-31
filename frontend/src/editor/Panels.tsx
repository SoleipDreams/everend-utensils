import { useRef, useState, type ReactNode } from "react";
import { Crop, ImageOff, ImagePlus, Link2, Link2Off, Ratio, RotateCcw, Trash2 } from "lucide-react";
import { annotationTypeLabel, objectTypeLabel, type EditorLabels } from "./labels";
import { boundsChanges } from "./gestures";
import { styleChanges } from "./textFormat";
import type { TextRun } from "./textEdits";
import type { PdfAnnotation, PdfBounds, PdfDocumentOperations, PdfEditorObject, PdfInspection, PdfPageDescriptor } from "./types";

/** Typing "1" on the way to "120" must not be rewritten, so the text stays local until it is a number. */
function NumberInput({ value, onChange, onFocus, min }: { onFocus?: () => void; value: number; onChange: (value: number) => void; min?: number }) {
  const [draft, setDraft] = useState<string | null>(null);
  return <input type="number" min={min} onFocus={onFocus} value={draft ?? String(Math.round(value * 100) / 100)} onBlur={() => setDraft(null)} onChange={(event) => {
    setDraft(event.target.value);
    const next = Number(event.target.value);
    if (event.target.value.trim() && Number.isFinite(next) && (min === undefined || next >= min)) onChange(next);
  }} />;
}

const ROTATABLE = new Set(["text", "stamp", "image", "signature_visual", "shape", "ink"]);
const FONT_VARIANTS: Record<string, [string, string, string, string]> = { helv: ["helv", "hebo", "heit", "hebi"], times: ["tiro", "tibo", "tiit", "tibi"], courier: ["cour", "cobo", "coit", "cobi"] };

export function ObjectProperties({ object, onChange, onDelete, onRevert, onReplaceImage, onRestoreProportions, labels: c }: {
  object: PdfEditorObject; onChange: (changes: Partial<PdfEditorObject>, field: string) => void; onDelete: () => void; onRevert: () => void; onReplaceImage: () => void; onRestoreProportions: () => void; labels: EditorLabels;
}) {
  const updateBounds = (key: keyof PdfBounds, value: number) => onChange({ bounds: { ...object.bounds, [key]: value } }, key);
  const [linked, setLinked] = useState(true);
  // The proportion is the one before typing: on the way to "120" the width is 1 for a moment.
  const sizeBefore = useRef(object.bounds);
  const rememberSize = () => { sizeBefore.current = object.bounds; };
  const updateSize = (key: "width" | "height", value: number) => {
    const { width, height } = sizeBefore.current;
    const other = linked ? { [key === "width" ? "height" : "width"]: Math.max(0.5, key === "width" ? value * height / width : value * width / height) } : {};
    onChange(boundsChanges(object, { ...object.bounds, [key]: value, ...other }), `size-${key}`);
  };
  const updateStyle = (changes: Partial<PdfEditorObject["style"]>) => onChange(styleChanges(object, changes), Object.keys(changes).join());
  const updatePayload = (changes: Record<string, unknown>) => onChange({ payload: { ...object.payload, ...changes } }, Object.keys(changes).join());
  const { type } = object;
  const isOriginal = type === "edit_text" || type === "edit_image";
  const deleted = type === "edit_image" && object.payload.action === "delete";

  // Edited paragraphs keep a style per fragment; changing it here applies to all of them.
  const restyleRuns = (style: Partial<PdfEditorObject["style"]>, change: (run: TextRun) => TextRun) => onChange({
    style: { ...object.style, ...style },
    payload: { ...object.payload, ...(Array.isArray(object.payload.runs) ? { runs: (object.payload.runs as TextRun[]).map(change) } : {}) },
  }, Object.keys(style).join());
  const setColor = (color: string) => type === "edit_text" ? restyleRuns({ color }, (run) => ({ ...run, color: parseInt(color.slice(1), 16) })) : updateStyle({ color });
  const setFontSize = (size: number) => {
    if (type !== "edit_text") { updateStyle({ font_size: size }); return; }
    const factor = size / (object.style.font_size || size);
    restyleRuns({ font_size: size }, (run) => ({ ...run, size: Math.round((run.size || size) * factor * 100) / 100 }));
  };
  const family = Object.keys(FONT_VARIANTS).find((key) => FONT_VARIANTS[key].includes(object.style.font_name || "helv")) || "helv";
  const variant = Math.max(0, FONT_VARIANTS[family].indexOf(object.style.font_name || "helv"));

  if (type === "edit_annotation") {
    const original = object.payload.original as PdfAnnotation;
    return <div className="property-form">
      <span className="property-type annotation-type">{annotationTypeLabel(original.type, c)}</span>
      {original.author && <p className="annotation-author">{c.annotationAuthor}: {original.author}</p>}
      <label className="annotation-field">{original.type === "FreeText" ? c.text : c.annotationComment}<textarea value={String(object.payload.text ?? original.text)} onChange={(event) => updatePayload({ text: event.target.value === original.text ? undefined : event.target.value })} /></label>
      {original.can_edit_color && <label className="annotation-field">{c.color}<input type="color" value={String(object.payload.color ?? original.color ?? "#000000")} onChange={(event) => updatePayload({ color: event.target.value === original.color ? undefined : event.target.value })} /></label>}
      <button className="secondary-button compact" onClick={onRevert}><RotateCcw size={15} />{c.revert}</button>
      <button className="danger-property" onClick={onDelete}><Trash2 size={15} />{c.deleteAnnotation}</button>
    </div>;
  }

  return <div className="property-form">
    <span className="property-type">{objectTypeLabel(type, c)}</span>
    {type === "redaction" && <p className="property-hint">{c.redactionHint}</p>}
    {type === "edit_image" && <div className="property-actions">
      <button className="secondary-button compact" onClick={onReplaceImage}><ImagePlus size={15} />{c.replaceImage}</button>
      {deleted ? <p className="property-hint">{c.imageDeleted}</p> : <button className="danger-property" onClick={onDelete}><ImageOff size={15} />{c.deleteImage}</button>}
    </div>}
    {["text", "stamp", "note"].includes(type) && <label>{c.text}<textarea value={String(object.payload.text || "")} onChange={(event) => updatePayload({ text: event.target.value })} /></label>}
    {type === "stamp" && <div className="stamp-presets">{[c.approved, c.reviewed, c.confidential, c.draft, c.paid].map((text) => <button key={text} onClick={() => updatePayload({ text })}>{text}</button>)}</div>}
    {type === "link" && <label>URL<input value={String(object.payload.url || "")} onChange={(event) => updatePayload({ url: event.target.value })} /></label>}
    {type === "form_field" && <>
      {!object.payload.existing && <label>{c.fieldType}<select value={String(object.payload.field_type || "text")} onChange={(event) => updatePayload({ field_type: event.target.value })}>{([["text", c.fieldText], ["multiline", c.fieldMultiline], ["checkbox", c.fieldCheckbox], ["radio", c.fieldRadio], ["combo", c.fieldCombo], ["list", c.fieldList], ["signature", c.fieldSignature]] as const).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>}
      <label>{c.name}<input value={String(object.payload.name || "")} readOnly={Boolean(object.payload.existing)} onChange={(event) => updatePayload({ name: event.target.value })} /></label>
      <label>{c.value}<input value={String(object.payload.value || "")} onChange={(event) => updatePayload({ value: event.target.value })} /></label>
      <label>{c.help}<input value={String(object.payload.help || "")} onChange={(event) => updatePayload({ help: event.target.value })} /></label>
      {["combo", "list"].includes(String(object.payload.field_type)) && <label>{c.options}<input value={Array.isArray(object.payload.options) ? object.payload.options.join(", ") : ""} onChange={(event) => updatePayload({ options: event.target.value.split(",").map((value) => value.trimStart()) })} onBlur={() => updatePayload({ options: (object.payload.options as string[] | undefined || []).map((value) => value.trim()).filter(Boolean) })} /></label>}
      <label className="check-row"><input type="checkbox" checked={Boolean(object.payload.required)} onChange={(event) => updatePayload({ required: event.target.checked })} />{c.required}</label>
      <label className="check-row"><input type="checkbox" checked={Boolean(object.payload.read_only)} onChange={(event) => updatePayload({ read_only: event.target.checked })} />{c.readOnly}</label>
    </>}
    {["text", "stamp"].includes(type) && <>
      <label>{c.font}<select value={family} onChange={(event) => updateStyle({ font_name: FONT_VARIANTS[event.target.value][variant] })}><option value="helv">Helvetica / Arial</option><option value="times">Times</option><option value="courier">Courier</option></select></label>
      <div className="property-toggles"><button aria-pressed={variant % 2 === 1} onClick={() => updateStyle({ font_name: FONT_VARIANTS[family][variant ^ 1] })}><b>{c.bold}</b></button><button aria-pressed={variant >= 2} onClick={() => updateStyle({ font_name: FONT_VARIANTS[family][variant ^ 2] })}><em>{c.italic}</em></button></div>
    </>}
    {["text", "edit_text", "stamp"].includes(type) && <div className="property-grid">
      <label>{c.fontSize}<NumberInput min={4} value={object.style.font_size || 14} onChange={setFontSize} /></label>
      <label>{c.alignment}<select value={object.style.align || "left"} onChange={(event) => updateStyle({ align: event.target.value as "left" | "center" | "right" | "justify" })}><option value="left">{c.left}</option><option value="center">{c.center}</option><option value="right">{c.right}</option>{type === "edit_text" && <option value="justify">{c.justify}</option>}</select></label>
    </div>}
    {!["edit_image", "image", "signature_visual", "redaction", "link", "form_field", "note"].includes(type) && <label>{c.color}<input type="color" value={object.style.color || "#172033"} onChange={(event) => setColor(event.target.value)} /></label>}
    {["ink", "shape", "stamp"].includes(type) && <label>{c.strokeWidth}<NumberInput min={0.25} value={object.style.stroke_width || 1.5} onChange={(value) => updateStyle({ stroke_width: value })} /></label>}
    {type === "stamp" && <label className="check-row"><input type="checkbox" checked={Boolean(object.payload.border)} onChange={(event) => updatePayload({ border: event.target.checked })} />{c.border}</label>}
    {type === "shape" && !["line", "arrow"].includes(String(object.payload.shape)) && <label className="check-row"><input type="checkbox" checked={Boolean(object.style.filled)} onChange={(event) => updateStyle({ filled: event.target.checked })} />{c.filled}</label>}
    {(type === "redaction" || (type === "shape" && object.style.filled)) && <label>{c.fill}<input type="color" value={object.style.fill || "#ffffff"} onChange={(event) => updateStyle({ fill: event.target.value })} /></label>}
    {(["image", "signature_visual"].includes(type) || (type === "edit_image" && object.payload.action === "replace")) && <label className="check-row"><input type="checkbox" checked={object.payload.keep_proportion !== false} onChange={(event) => updatePayload({ keep_proportion: event.target.checked })} />{c.keepProportion}</label>}
    {["text", "edit_text", "stamp", "ink", "shape", "highlight", "underline", "strikeout", "note"].includes(type) && <label>{c.opacity}<input type="range" min="0.1" max="1" step="0.05" value={object.style.opacity ?? 1} onChange={(event) => updateStyle({ opacity: Number(event.target.value) })} /></label>}
    {!deleted && <div className="property-grid">
      <label>X<NumberInput value={object.bounds.x} onChange={(value) => updateBounds("x", value)} /></label>
      <label>Y<NumberInput value={object.bounds.y} onChange={(value) => updateBounds("y", value)} /></label>
      <label>{c.width}<NumberInput min={1} value={object.bounds.width} onFocus={rememberSize} onChange={(value) => updateSize("width", value)} /></label>
      <label>{c.height}<NumberInput min={1} value={object.bounds.height} onFocus={rememberSize} onChange={(value) => updateSize("height", value)} /></label>
      {ROTATABLE.has(type) && <label>{c.rotation}<NumberInput value={object.rotation} onChange={(value) => onChange({ rotation: ((value % 360) + 360) % 360 }, "rotation")} /></label>}
      <label>{c.layer}<NumberInput min={0} value={object.z_index} onChange={(value) => onChange({ z_index: Math.round(value) }, "z_index")} /></label>
    </div>}
    {!deleted && <div className="property-actions">
      <button className="secondary-button compact size-link" aria-pressed={linked} onClick={() => { rememberSize(); setLinked(!linked); }}>{linked ? <Link2 size={15} /> : <Link2Off size={15} />}{c.linkSize}</button>
      {["image", "signature_visual", "edit_image", "ink"].includes(type) && <button className="secondary-button compact" onClick={onRestoreProportions}><Ratio size={15} />{c.restoreProportions}</button>}
    </div>}
    {isOriginal && <button className="secondary-button compact" onClick={onRevert}><RotateCcw size={15} />{c.revert}</button>}
    {type !== "edit_image" && !(type === "form_field" && object.payload.existing) && <button className="danger-property" onClick={onDelete}><Trash2 size={15} />{type === "edit_text" ? c.deleteText : c.delete}</button>}
  </div>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="overview-section"><div className="overview-section-heading"><strong>{title}</strong></div>{children}</section>;
}

export function DocumentPanel({ inspection, operations, onOperations, page, onDrawCrop, onApplyCropToAll, onRemoveCrop, labels: c }: {
  inspection: PdfInspection; operations: PdfDocumentOperations; onOperations: (changes: PdfDocumentOperations, field: string) => void;
  page: PdfPageDescriptor; onDrawCrop: () => void; onApplyCropToAll: () => void; onRemoveCrop: () => void; labels: EditorLabels;
}) {
  const metadata = operations.metadata || {};
  const formatBytes = (bytes: number) => bytes < 1024 ? `${bytes} B` : bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return <div className="document-overview property-form">
    <div className="overview-intro"><strong title={inspection.path}>{inspection.name}</strong><p>{c.overviewDescription}</p></div>
    <Section title={c.headerFooter}>
      <label>{c.header}<input value={operations.header || ""} onChange={(event) => onOperations({ header: event.target.value }, "header")} /></label>
      <label>{c.footer}<input value={operations.footer || ""} onChange={(event) => onOperations({ footer: event.target.value }, "footer")} /></label>
      <label>{c.watermark}<input value={operations.watermark || ""} onChange={(event) => onOperations({ watermark: event.target.value }, "watermark")} /></label>
      <label className="check-row"><input type="checkbox" checked={Boolean(operations.page_numbers)} onChange={(event) => onOperations({ page_numbers: event.target.checked }, "page_numbers")} />{c.numbers}</label>
    </Section>
    <Section title={c.cropSection}>
      <p className="property-hint">{page.crop ? `${Math.round(page.crop.width)} × ${Math.round(page.crop.height)} pt` : c.cropHint}</p>
      <div className="property-actions"><button className="secondary-button compact" onClick={onDrawCrop}><Crop size={15} />{c.cropDraw}</button>
        {page.crop && <><button className="secondary-button compact" onClick={onApplyCropToAll}>{c.cropAll}</button><button className="secondary-button compact" onClick={onRemoveCrop}>{c.cropRemove}</button></>}</div>
    </Section>
    <Section title={c.metadata}>
      {([["title", c.metadataTitle], ["author", c.metadataAuthor], ["subject", c.metadataSubject]] as const).map(([key, label]) => <label key={key}>{label}<input value={metadata[key] || ""} onChange={(event) => onOperations({ metadata: { ...metadata, [key]: event.target.value } }, `metadata-${key}`)} /></label>)}
    </Section>
    <Section title={c.documentInfo}>
      <div className="overview-stat-grid">
        <div className="overview-stat"><strong>{inspection.page_count}</strong><span>{c.pages}</span></div>
        <div className="overview-stat"><strong>{inspection.image_count}</strong><span>{c.images}</span></div>
        <div className="overview-stat"><strong>{formatBytes(inspection.size)}</strong><span>PDF</span></div>
      </div>
      {inspection.fonts.length ? <div className="font-list">{inspection.fonts.map((font) => <span className="font-chip" key={font} title={font}>{font}</span>)}</div> : <p className="overview-empty">{c.noFonts}</p>}
    </Section>
  </div>;
}
