import { useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { languageOptions, type Language } from "../i18n";
import { documentCopy } from "./documentTools";

const names = new Set(["ocr_language", "all_pages", "password", "allow_print", "allow_copy", "allow_modify"]);
export function isDocumentParameter(name: string): boolean { return names.has(name); }

type Props = { name: string; operation: string; value: unknown; language: Language; onChange: (value: unknown) => void };

export default function DocumentParameter({ name, operation, value, language, onChange }: Props) {
  const copy = documentCopy(language);
  const [visible, setVisible] = useState(false);
  if (name === "password") {
    const toggle = visible ? copy.hidePassword : copy.showPassword;
    return <div className="batch-field document-password-field">
      <label htmlFor="document-password">{operation === "protect_pdf" ? copy.newPassword : copy.password}</label>
      <span className="document-password">
        <input id="document-password" type={visible ? "text" : "password"} value={String(value ?? "")} autoComplete="new-password" spellCheck={false} aria-describedby="document-password-hint" onChange={(event) => onChange(event.target.value)} />
        <button type="button" aria-label={toggle} title={toggle} onClick={() => setVisible((current) => !current)}>{visible ? <EyeOff size={16} /> : <Eye size={16} />}</button>
      </span>
      <small id="document-password-hint">{operation === "protect_pdf" ? copy.newPasswordHint : copy.passwordHint}</small>
    </div>;
  }
  if (name === "ocr_language") {
    return <label className="batch-field"><span>{copy.ocrLanguage}</span><select value={String(value)} onChange={(event) => onChange(event.target.value)}><option value="auto">{copy.ocrAuto}</option>{languageOptions.map((option) => <option value={option.value} key={option.value}>{option.nativeLabel}</option>)}</select></label>;
  }
  const label = { all_pages: copy.allPages, allow_print: copy.allowPrint, allow_copy: copy.allowCopy, allow_modify: copy.allowModify }[name];
  const hint = name === "all_pages" ? copy.allPagesHint : name === "allow_modify" ? copy.permissionHint : "";
  return <label className="batch-check"><input type="checkbox" checked={value === true} onChange={(event) => onChange(event.target.checked)} /><span><strong>{label}</strong>{hint && <small>{hint}</small>}</span></label>;
}
