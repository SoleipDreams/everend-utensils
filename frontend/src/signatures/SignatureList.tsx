import type { Language } from "../i18n";
import { signatureCopy } from "./copy";
import { signingCopy } from "./signingCopy";
import "./signatures.css";

/** A signature as the engine describes it. Tools count pages from 1 and the editor from 0. */
export type PdfSignature = {
  field_name: string;
  signer?: string | null;
  signed_at?: string | null;
  timestamped?: boolean;
  status?: "intact" | "extended" | "altered" | "broken" | "unreadable";
  certification?: "no_changes" | "fill_forms" | "annotate" | null;
  certificate_expired?: boolean;
  page?: number | null;
  page_index?: number | null;
};

export type SignatureDetails = { signatures?: PdfSignature[]; removed_signatures?: PdfSignature[]; empty_signature_fields?: Array<{ name: string; page: number | null }>; signing?: { timestamped: boolean; warnings: string[] } };

export function signatureDate(value: string | null | undefined, language: Language): string {
  const date = value ? new Date(value) : null;
  return date && !Number.isNaN(date.getTime()) ? new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" }).format(date) : signatureCopy(language).noDate;
}

export function describeSignature(signature: PdfSignature, language: Language): string {
  return `${signature.signer || signatureCopy(language).unknownSigner} · ${signatureDate(signature.signed_at, language)}`;
}

/** Who signed and when. With `detailed`, also what happened to the document afterwards. */
export function SignatureList({ signatures, language, detailed = false }: { signatures: PdfSignature[]; language: Language; detailed?: boolean }) {
  const copy = signatureCopy(language);
  const certification = { no_changes: copy.certifiedNoChanges, fill_forms: copy.certifiedFillForms, annotate: copy.certifiedAnnotate };
  const pageOf = (item: PdfSignature) => item.page ?? (typeof item.page_index === "number" ? item.page_index + 1 : null);
  return <ul className="signature-list">{signatures.map((signature, index) => <li key={`${index}-${signature.field_name}`} data-status={detailed ? signature.status : undefined}>
    <strong>{signature.signer || copy.unknownSigner}</strong>
    <span>{signatureDate(signature.signed_at, language)}{detailed && signature.timestamped ? ` (${copy.timestamped})` : ""}{pageOf(signature) ? ` · ${copy.page} ${pageOf(signature)}` : ""}</span>
    {detailed && signature.status && <span className="signature-status">{copy[signature.status]}</span>}
    {detailed && signature.certification && <span>{certification[signature.certification]}</span>}
    {detailed && signature.certificate_expired && <span className="signature-status">{copy.expired}</span>}
  </li>)}</ul>;
}

/** What a tool reports about the signatures of one file. */
export function SignatureResult({ details, language }: { details: SignatureDetails; language: Language }) {
  const copy = signatureCopy(language);
  if (details.signing) {
    const { timestamped, warnings } = details.signing;
    return <section className="document-summary signature-result" role="status"><strong>{timestamped ? signingCopy(language).timestamped : signingCopy(language).signed}</strong>
      {warnings.includes("key_usage") && <p>{copy.keyUsage}</p>}{warnings.includes("tsa_unencrypted") && <p>{copy.tsaHttp}</p>}</section>;
  }
  const { signatures, removed_signatures: removed, empty_signature_fields: empty } = details;
  if (!signatures && !removed?.length) return null;
  return <section className="document-summary signature-result" role="status">
    {signatures && (signatures.length ? <><SignatureList signatures={signatures} language={language} detailed /><small>{copy.disclaimer}</small></> : <strong>{copy.noSignatures}</strong>)}
    {signatures && Boolean(empty?.length) && <p>{copy.emptyFields}: {empty!.map((field) => field.page ? `${field.name} (${copy.page} ${field.page})` : field.name).join(", ")}</p>}
    {Boolean(removed?.length) && <><p>{copy.removed}</p><SignatureList signatures={removed!} language={language} /></>}
  </section>;
}
