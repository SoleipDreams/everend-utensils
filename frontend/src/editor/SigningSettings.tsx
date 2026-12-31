import { useEffect, useMemo, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { FileSignature, TriangleAlert } from "lucide-react";
import { requestBridge } from "../bridge";
import type { Language } from "../i18n";
import { signatureCopy } from "../signatures/copy";
import { SignatureList, type PdfSignature } from "../signatures/SignatureList";
import type { EditorLabels } from "./labels";
import type { DocumentEditManifestV1, PdfEditorObject, PdfInspection } from "./types";

/** `choice` is what the person decided about the signatures that the changes invalidate. */
export type Signing = { enabled: boolean; choice: "" | "remove" | "resign"; certificatePath: string; password: string; tsaUrl: string; visible: boolean; field: string };
export const NO_SIGNING: Signing = { enabled: false, choice: "", certificatePath: "", password: "", tsaUrl: "", visible: true, field: "" };

export type SignatureCheck = { kept: PdfSignature[]; affected: PdfSignature[]; can_sign: boolean; can_add_stamp: boolean };

function mayHoldSignatures(inspection: PdfInspection, manifest: DocumentEditManifestV1): boolean {
  return inspection.signatures.some((item) => item.signed) || manifest.pages.some((page) => page.source_path && page.source_path !== inspection.path);
}

/** Asks the engine, which is the one that knows whether a change respects a signature. */
export async function checkSignatures(inspection: PdfInspection, manifest: DocumentEditManifestV1, password: string, stampId?: string): Promise<SignatureCheck | null> {
  if (!mayHoldSignatures(inspection, manifest)) return null;
  const response = await requestBridge("check_pdf_signatures", { input_file: inspection.path, manifest, password, signature: stampId ? { stamp_object_id: stampId } : undefined });
  if (!response.ok || !response.signature_check) throw new Error(String(response.reason || "check_pdf_signatures"));
  return response.signature_check as SignatureCheck;
}

/** Repeats the check while the export dialog is open. `ready` is false until there is an answer for the current settings. */
export function useSignatureCheck(inspection: PdfInspection | null, manifest: DocumentEditManifestV1 | null, password: string, stampId?: string) {
  const key = useMemo(() => inspection && manifest && mayHoldSignatures(inspection, manifest) ? JSON.stringify([manifest.source, manifest.pages.map((page) => ({ ...page, text_blocks: undefined })), manifest.objects, manifest.document_operations, manifest.export_options, stampId]) : null, [inspection, manifest, stampId]);
  const [state, setState] = useState<{ key: string | null; check: SignatureCheck | null; error: string | null }>({ key: null, check: null, error: null });
  useEffect(() => {
    if (!inspection || !manifest || !key) return;
    let disposed = false;
    checkSignatures(inspection, manifest, password, stampId).then(
      (check) => { if (!disposed) setState({ key, check, error: null }); },
      (reason) => { if (!disposed) setState({ key, check: null, error: reason instanceof Error ? reason.message : String(reason) }); },
    );
    return () => { disposed = true; };
  }, [key]);
  const ready = state.key === key;
  return { check: ready ? state.check : null, error: ready ? state.error : null, ready };
}

/** The drawn signature that the digital one uses as its stamp. */
export function stampObject(signing: Signing, objects: PdfEditorObject[], pageId?: string): PdfEditorObject | undefined {
  if (!signing.enabled || !signing.visible || signing.field) return undefined;
  const drawings = objects.filter((item) => item.type === "signature_visual");
  return drawings.find((item) => item.page_id === pageId) ?? drawings[0];
}

export function signingError(signing: Signing, check: SignatureCheck | null, c: EditorLabels, language: Language): string | null {
  const copy = signatureCopy(language);
  if (check?.affected.length && signing.choice !== (signing.enabled ? "resign" : "remove")) return copy.chooseFirst;
  if (!signing.enabled) return null;
  if (check && !check.can_sign) return copy.locked;
  if (check && !check.can_add_stamp && signing.visible && !signing.field) return copy.noStamp;
  return signing.certificatePath ? null : c.certificateMissing;
}

export function toSignature(signing: Signing, pageIndex: number, c: EditorLabels, language: Language, stampId?: string): Record<string, unknown> | undefined {
  if (!signing.enabled) return undefined;
  return {
    enabled: true, source: "file", certificate_path: signing.certificatePath, password: signing.password, tsa_url: signing.tsaUrl.trim(),
    visible: signing.visible || Boolean(signing.field), page_index: Math.max(0, pageIndex), reason: c.signatureReason, stamp_label: signatureCopy(language).stampLabel,
    ...(signing.field ? { field_name: signing.field } : {}), ...(stampId ? { stamp_object_id: stampId } : {}),
  };
}

type Props = { value: Signing; onChange: (value: Signing) => void; inspection: PdfInspection; check: SignatureCheck | null; ready: boolean; error: string | null; labels: EditorLabels; language: Language };

export function SigningSettings({ value, onChange, inspection, check, ready, error, labels: c, language }: Props) {
  const copy = signatureCopy(language);
  const update = (changes: Partial<Signing>) => onChange({ ...value, ...changes });
  const emptyFields = inspection.signatures.filter((item) => !item.signed);
  const affected = check?.affected ?? [];

  async function chooseCertificate() {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "PKCS#12", extensions: ["p12", "pfx"] }] });
    if (typeof selected === "string") update({ certificatePath: selected });
  }

  return <section className="export-section">
    <div className="export-section-heading"><strong>{c.digitalSign}</strong><small>{c.signatureDescription}</small></div>
    {!ready && <p className="export-note" role="status">{copy.checking}</p>}
    {error && <p className="export-warning" role="alert"><TriangleAlert size={16} />{error}</p>}
    {check && check.kept.length > 0 && <div className="signature-choice"><strong>{copy.kept}</strong><SignatureList signatures={check.kept} language={language} detailed /></div>}
    {affected.length > 0 && <div className="signature-choice" role="radiogroup" aria-label={copy.affected}>
      <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.affected}</p>
      <SignatureList signatures={affected} language={language} />
      <div className="export-choice-grid">
        {([["remove", copy.remove, copy.removeHint], ["resign", copy.resign, copy.resignHint]] as const).map(([choice, title, hint]) => <label key={choice} className={`export-choice ${value.choice === choice ? "selected" : ""}`}>
          <input type="radio" name="pdf-signatures" checked={value.choice === choice} onChange={() => update({ choice, enabled: choice === "resign" })} /><span><strong>{title}</strong><small>{hint}</small></span>
        </label>)}
      </div>
    </div>}
    {check && !check.can_sign && <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.locked}</p>}
    {!affected.length && <label className="export-check"><input type="checkbox" checked={value.enabled} disabled={check?.can_sign === false && !value.enabled} onChange={(event) => update({ enabled: event.target.checked, choice: "" })} /><span><strong>{c.enableSignature}</strong></span></label>}
    {value.enabled && <div className="signature-options">
      <button className="secondary-button" onClick={() => void chooseCertificate()}><FileSignature size={16} />{value.certificatePath ? value.certificatePath.split(/[\\/]/).pop() : c.certificate}</button>
      <label>{c.certificatePassword}<input type="password" value={value.password} onChange={(event) => update({ password: event.target.value })} autoComplete="off" /></label>
      <p className="export-note">{copy.forgotten}</p>
      {emptyFields.length > 0 && <label>{copy.place}<select value={value.field} onChange={(event) => update({ field: event.target.value })}>
        <option value="">{copy.newPlace}</option>
        {emptyFields.map((item) => <option key={item.field_name} value={item.field_name}>{item.field_name}{item.page_index === null ? "" : ` (${copy.page} ${item.page_index + 1})`}</option>)}
      </select></label>}
      {!value.field && <label className="signature-toggle"><input type="checkbox" checked={value.visible} onChange={(event) => update({ visible: event.target.checked })} />{c.visibleSignature}</label>}
      {check && !check.can_add_stamp && value.visible && !value.field && <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.noStamp}</p>}
      <label>{c.tsa}<input type="url" value={value.tsaUrl} onChange={(event) => update({ tsaUrl: event.target.value })} placeholder="https://tsa.example.com" /></label>
      {value.tsaUrl.trim() && <p className="export-note">{copy.tsaNetwork}</p>}
      {/^\s*http:/i.test(value.tsaUrl) && <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.tsaHttp}</p>}
    </div>}
  </section>;
}
