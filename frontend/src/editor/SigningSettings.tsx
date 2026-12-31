import { useEffect, useMemo, useState } from "react";
import { FileSignature, TriangleAlert } from "lucide-react";
import { requestBridge } from "../bridge";
import type { Language } from "../i18n";
import { signatureCopy } from "../signatures/copy";
import { SignatureList, type PdfSignature } from "../signatures/SignatureList";
import { signingCopy } from "../signatures/signingCopy";
import type { EditorLabels } from "./labels";
import type { DocumentEditManifestV1, PdfBounds, PdfEditorObject, PdfInspection, PdfPageDescriptor } from "./types";

/** Where the key comes from. Windows also lists the certificates of cards and tokens. */
export type CertificateSource = "file" | "windows";

/** Lives only in memory. It is never part of the document, because the document goes to drafts and to the history. */
export type Signing = {
  enabled: boolean;
  /** What the person decided about the signatures that the changes invalidate. */
  choice: "" | "remove" | "resign";
  source: CertificateSource; certificatePath: string; password: string;
  /** Fingerprint and name of the certificate chosen in Windows. */
  certificateId: string; certificateName: string;
  /** A password was typed, used and forgotten. */
  passwordUsed: boolean;
  tsaUrl: string;
  /** An empty field of the PDF, which already has its place. */
  field: string;
  stamp: "text" | "drawing" | "none";
  drawingId?: string;
  area?: { pageId: string; bounds: PdfBounds };
};
export const NO_SIGNING: Signing = { enabled: false, choice: "", source: "file", certificatePath: "", password: "", certificateId: "", certificateName: "", passwordUsed: false, tsaUrl: "", field: "", stamp: "text" };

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
  if (!signing.enabled || signing.stamp !== "drawing" || signing.field) return undefined;
  const drawings = objects.filter((item) => item.type === "signature_visual");
  return drawings.find((item) => item.id === signing.drawingId) ?? drawings.find((item) => item.page_id === pageId) ?? drawings[0];
}

export function signingError(signing: Signing, check: SignatureCheck | null, c: EditorLabels, language: Language, stampId?: string): string | null {
  const copy = signatureCopy(language);
  if (check?.affected.length && signing.choice !== (signing.enabled ? "resign" : "remove")) return copy.chooseFirst;
  if (!signing.enabled) return null;
  if (check && !check.can_sign) return copy.locked;
  const windows = signing.source === "windows";
  if (windows && !signing.certificateId) return signingCopy(language).choose;
  if (!windows && !signing.certificatePath) return c.certificateMissing;
  if (check && !check.can_add_stamp && signing.stamp !== "none" && !signing.field) return c.stampBlocked;
  if (signing.stamp === "drawing" && !signing.field && !stampId) return c.drawingMissing;
  return !windows && signing.passwordUsed && !signing.password ? c.passwordAgain : null;
}

/** The marked place, measured like the engine does: on the page once it is cropped. */
export function stampPlace(signing: Signing, pages: PdfPageDescriptor[], activeIndex: number): { page_index: number; box?: PdfBounds } {
  const index = signing.stamp === "text" && signing.area ? pages.findIndex((page) => page.id === signing.area!.pageId) : -1;
  if (index < 0) return { page_index: Math.max(0, activeIndex) };
  const { bounds } = signing.area!;
  const crop = pages[index].crop;
  return { page_index: index, box: { ...bounds, x: bounds.x - (crop?.x || 0), y: bounds.y - (crop?.y || 0) } };
}

export function toSignature(signing: Signing, pages: PdfPageDescriptor[], activeIndex: number, c: EditorLabels, language: Language, stampId?: string): Record<string, unknown> | undefined {
  if (!signing.enabled) return undefined;
  return {
    enabled: true, source: signing.source, ...(signing.source === "windows" ? { certificate_id: signing.certificateId } : { certificate_path: signing.certificatePath, password: signing.password }), tsa_url: signing.tsaUrl.trim(),
    visible: signing.stamp !== "none" || Boolean(signing.field), reason: c.signatureReason, stamp_label: signatureCopy(language).stampLabel,
    ...stampPlace(signing, pages, activeIndex),
    ...(signing.field ? { field_name: signing.field, box: undefined } : {}), ...(stampId ? { stamp_object_id: stampId } : {}),
  };
}

/** The signatures that will not survive, and the decision that only the person can take. */
export function AffectedChoice({ value, onChange, affected, language }: { value: Signing; onChange: (changes: Partial<Signing>) => void; affected: PdfSignature[]; language: Language }) {
  const copy = signatureCopy(language);
  return <div className="signature-choice" role="radiogroup" aria-label={copy.affected}>
    <p className="export-warning" role="note"><TriangleAlert size={16} />{copy.affected}</p>
    <SignatureList signatures={affected} language={language} />
    <div className="export-choice-grid">
      {([["remove", copy.remove, copy.removeHint], ["resign", copy.resign, copy.resignHint]] as const).map(([choice, title, hint]) => <label key={choice} className={`export-choice ${value.choice === choice ? "selected" : ""}`}>
        <input type="radio" name="pdf-signatures" checked={value.choice === choice} onChange={() => onChange({ choice, enabled: choice === "resign" })} /><span><strong>{title}</strong><small>{hint}</small></span>
      </label>)}
    </div>
  </div>;
}

type SummaryProps = { value: Signing; onChange: (changes: Partial<Signing>) => void; onOpen: () => void; check: SignatureCheck | null; ready: boolean; error: string | null; labels: EditorLabels; language: Language };

/** What the export dialog says about signatures. Everything else is in their own window. */
export function SigningSummary({ value, onChange, onOpen, check, ready, error, labels: c, language }: SummaryProps) {
  const copy = signatureCopy(language);
  const affected = check?.affected ?? [];
  const summary = !value.enabled ? c.signSummaryNone : value.source === "windows" ? (value.certificateId ? signingCopy(language).summary.replace("{name}", value.certificateName) : signingCopy(language).choose) : !value.certificatePath ? c.certificateMissing : c.signSummary.replace("{name}", value.certificatePath.split(/[\\/]/).pop() || "");
  return <section className="export-section signature-summary">
    <div className="export-section-heading"><strong>{c.digitalSign}</strong><small>{summary}</small></div>
    {!ready && <p className="export-note" role="status">{copy.checking}</p>}
    {error && <p className="export-warning" role="alert"><TriangleAlert size={16} />{error}</p>}
    {check && check.kept.length > 0 && <div className="signature-choice"><strong>{copy.kept}</strong><SignatureList signatures={check.kept} language={language} detailed /></div>}
    {affected.length > 0 && <AffectedChoice value={value} onChange={onChange} affected={affected} language={language} />}
    <button className="secondary-button" onClick={onOpen}><FileSignature size={16} />{c.signWindow}…</button>
  </section>;
}
