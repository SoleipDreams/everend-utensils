import { TriangleAlert } from "lucide-react";
import type { EditorLabels } from "./labels";
import type { PdfEncryption } from "./types";

export type Protection = { enabled: boolean; password: string; repeated: string; allowPrint: boolean; allowCopy: boolean; allowModify: boolean };
export const NO_PROTECTION: Protection = { enabled: false, password: "", repeated: "", allowPrint: true, allowCopy: true, allowModify: true };

export function protectionError(value: Protection, c: EditorLabels): string | null {
  if (!value.enabled) return null;
  if (!value.password) return c.passwordMissing;
  if (new TextEncoder().encode(value.password).length > 127) return c.passwordTooLong;
  return value.password === value.repeated ? null : c.passwordMismatch;
}

export function toEncryption(value: Protection): PdfEncryption | undefined {
  return value.enabled ? { user_password: value.password, allow_print: value.allowPrint, allow_copy: value.allowCopy, allow_modify: value.allowModify } : undefined;
}

export function ProtectionSettings({ value, onChange, sourceProtected, labels: c }: { value: Protection; onChange: (value: Protection) => void; sourceProtected: boolean; labels: EditorLabels }) {
  const update = (changes: Partial<Protection>) => onChange({ ...value, ...changes });
  const mismatch = Boolean(value.repeated) && value.password !== value.repeated;
  return <section className="export-section">
    <div className="export-section-heading"><strong>{c.protection}</strong><small>{c.protectionDescription}</small></div>
    {sourceProtected && !value.enabled && <p className="export-warning" role="note"><TriangleAlert size={16} />{c.unprotectedCopy}</p>}
    <label className="export-check"><input type="checkbox" checked={value.enabled} onChange={(event) => onChange(event.target.checked ? { ...value, enabled: true } : NO_PROTECTION)} /><span><strong>{c.enableProtection}</strong></span></label>
    {value.enabled && <div className="signature-options">
      <label>{c.openPassword}<input type="password" value={value.password} onChange={(event) => update({ password: event.target.value })} autoComplete="new-password" /></label>
      <label>{c.repeatPassword}<input type="password" value={value.repeated} aria-invalid={mismatch} onChange={(event) => update({ repeated: event.target.value })} autoComplete="new-password" /></label>
      {mismatch && <p className="export-field-error" role="status">{c.passwordMismatch}</p>}
      <fieldset className="permission-list"><legend>{c.permissions}</legend>
        {([["allowPrint", c.allowPrint], ["allowCopy", c.allowCopy], ["allowModify", c.allowModify]] as const).map(([key, label]) => <label key={key}><input type="checkbox" checked={value[key]} onChange={(event) => update({ [key]: event.target.checked })} />{label}</label>)}
      </fieldset>
      <p className="export-note">{c.passwordAdvice}</p>
    </div>}
  </section>;
}
