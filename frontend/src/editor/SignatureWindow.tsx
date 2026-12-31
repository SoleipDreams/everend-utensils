import { open } from "@tauri-apps/plugin-dialog";
import { FileSignature, MousePointerClick, PenLine, TriangleAlert } from "lucide-react";
import type { Language } from "../i18n";
import { signatureCopy } from "../signatures/copy";
import { SignatureList, type PdfSignature } from "../signatures/SignatureList";
import { signingCopy } from "../signatures/signingCopy";
import WindowsCertificates from "../signatures/WindowsCertificates";
import type { EditorLabels } from "./labels";
import { AffectedChoice, signingError, type CertificateSource, type SignatureCheck, type Signing } from "./SigningSettings";
import type { PdfInspection, PdfPageDescriptor } from "./types";
import { useDialog } from "./useDialog";

type Props = {
  value: Signing; onChange: (changes: Partial<Signing>) => void; inspection: PdfInspection; pages: PdfPageDescriptor[]; activeIndex: number;
  /** Page of the drawing that would be the stamp, if there is one. */
  drawingPage: number | null; stampId?: string;
  check: SignatureCheck | null; ready: boolean; error: string | null; labels: EditorLabels; language: Language;
  onCancel: () => void; onDone: () => void; onSign: () => void; onPlaceStamp: () => void; onChooseDrawing: (asStamp: boolean) => void;
};

/** Who signed the document, and signing it again with the own certificate or only with a drawing. */
export function SignatureWindow({ value, onChange, inspection, pages, activeIndex, drawingPage, stampId, check, ready, error, labels: c, language, onCancel, onDone, onSign, onPlaceStamp, onChooseDrawing }: Props) {
  const copy = signatureCopy(language);
  const dialog = useDialog<HTMLElement>(onCancel);
  const signed = inspection.signatures.filter((item) => item.signed) as PdfSignature[];
  const empty = inspection.signatures.filter((item) => !item.signed);
  const affected = check?.affected ?? [];
  const locked = check?.can_sign === false;
  const markedPage = value.area ? pages.findIndex((page) => page.id === value.area!.pageId) : -1;
  const problem = value.enabled ? signingError(value, check, c, language, stampId) : null;
  const sources: Array<{ id: CertificateSource; label: string }> = [{ id: "file", label: c.certificateFile }, { id: "windows", label: signingCopy(language).windowsSource }];

  async function chooseCertificate() {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "PKCS#12", extensions: ["p12", "pfx"] }] });
    if (typeof selected === "string") onChange({ certificatePath: selected, password: "", passwordUsed: false });
  }

  return <div className="editor-modal-backdrop"><section ref={dialog} tabIndex={-1} className="editor-export-modal signature-window" role="dialog" aria-modal="true" aria-labelledby="signature-window-title">
    <h2 id="signature-window-title">{c.signWindow}</h2>

    <section className="export-section">
      <div className="export-section-heading"><strong>{c.signInDocument}</strong><small>{signed.length ? copy.disclaimer : c.signNone}</small></div>
      {signed.length > 0 && <SignatureList signatures={signed} language={language} detailed />}
    </section>

    <section className="export-section">
      <div className="export-section-heading"><strong>{c.digitalSign}</strong></div>
      {!ready && <p className="export-note" role="status">{copy.checking}</p>}
      {error && <p className="export-warning" role="alert"><TriangleAlert size={16} />{error}</p>}
      {locked && <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.locked}</p>}
      {affected.length > 0
        ? <AffectedChoice value={value} onChange={onChange} affected={affected} language={language} />
        : <label className="export-check"><input type="checkbox" checked={value.enabled} disabled={locked && !value.enabled} onChange={(event) => onChange({ enabled: event.target.checked, choice: "", ...(event.target.checked && drawingPage !== null ? { stamp: "drawing" as const } : {}) })} /><span><strong>{c.signMine}</strong><small>{c.signMineHint}</small></span></label>}
      {value.enabled && <div className="signature-options">
        <fieldset><legend>{c.certificateSource}</legend>
          {sources.map((source) => <label key={source.id} className="signature-toggle"><input type="radio" name="certificate-source" checked={value.source === source.id} onChange={() => onChange({ source: source.id, password: "" })} />{source.label}</label>)}
          {value.source === "windows" ? <WindowsCertificates value={value.certificateId} onChange={(certificateId, certificateName) => onChange({ certificateId, certificateName })} language={language} /> : <><button className="secondary-button" onClick={() => void chooseCertificate()}><FileSignature size={16} />{value.certificatePath ? value.certificatePath.split(/[\\/]/).pop() : c.certificateChoose}</button>
          <label>{c.certificatePassword}<input type="password" value={value.password} onChange={(event) => onChange({ password: event.target.value })} autoComplete="off" /></label>
          <p className="export-note">{copy.forgotten}</p></>}
        </fieldset>
        {empty.length > 0 && <label>{copy.place}<select value={value.field} onChange={(event) => onChange({ field: event.target.value })}>
          <option value="">{copy.newPlace}</option>
          {empty.map((item) => <option key={item.field_name} value={item.field_name}>{item.field_name}{item.page_index === null ? "" : ` (${copy.page} ${item.page_index + 1})`}</option>)}
        </select></label>}
        {!value.field && <fieldset><legend>{c.stampLook}</legend>
          {([["text", c.stampText], ["drawing", c.stampDrawing], ["none", c.stampNone]] as const).map(([stamp, label]) => <label key={stamp} className="signature-toggle"><input type="radio" name="signature-stamp" checked={value.stamp === stamp} onChange={() => onChange({ stamp })} />{label}</label>)}
          {value.stamp === "text" && <><p className="export-note">{markedPage >= 0 ? c.stampAt.replace("{page}", String(markedPage + 1)) : c.stampDefault.replace("{page}", String(activeIndex + 1))}</p>
            <button className="secondary-button" onClick={onPlaceStamp}><MousePointerClick size={16} />{c.stampPlace}</button></>}
          {value.stamp === "drawing" && <><p className="export-note">{drawingPage === null ? c.drawingOwn : c.drawingUsed.replace("{page}", String(drawingPage + 1))}</p>
            <button className="secondary-button" onClick={() => onChooseDrawing(true)}><PenLine size={16} />{c.drawingChoose}</button></>}
          {check && !check.can_add_stamp && value.stamp !== "none" && <p className="export-warning" role="note"><TriangleAlert size={16} />{c.stampBlocked}</p>}
        </fieldset>}
        <details><summary>{c.signTimestamp}</summary>
          <label>{c.tsa}<input type="url" value={value.tsaUrl} onChange={(event) => onChange({ tsaUrl: event.target.value })} placeholder="https://tsa.example.com" /></label>
          <p className="export-note">{copy.tsaNetwork}</p>
          {/^\s*http:/i.test(value.tsaUrl) && <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.tsaHttp}</p>}
        </details>
      </div>}
    </section>

    <section className="export-section">
      <div className="export-section-heading"><strong>{c.visualOnly}</strong><small>{c.visualOnlyNote} {c.drawingOwn}</small></div>
      <button className="secondary-button" onClick={() => onChooseDrawing(false)}><PenLine size={16} />{c.drawingChoose}</button>
    </section>

    {problem && ready && <p className="export-note" role="status">{problem}</p>}
    <div className="modal-actions"><button className="secondary-button" onClick={onCancel}>{c.cancel}</button><button className="secondary-button" onClick={onDone}>{c.signDone}</button>
      {value.enabled && <button className="primary-button" disabled={!ready || Boolean(problem)} onClick={onSign}><FileSignature size={16} />{c.signNow}</button>}</div>
  </section></div>;
}
