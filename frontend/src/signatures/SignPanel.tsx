import { useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { FileSignature } from "lucide-react";
import type { Language } from "../i18n";
import type { ReviewPanelProps } from "../review/panels";
import { signatureCopy } from "./copy";
import { signingCopy } from "./signingCopy";
import WindowsCertificates from "./WindowsCertificates";
import "./signing.css";

export function signDefaults(language: Language): Record<string, unknown> {
  return { certificate_source: "file", certificate_path: "", certificate_id: "", certificate_password: "", visible: true, stamp_page: "last", stamp_corner: "bottom_right", stamp_label: signatureCopy(language).stampLabel, signature_reason: "", signature_location: "", tsa_url: "" };
}

/** Settings of the tool that signs several PDFs. What is typed here lives only in memory. */
export default function SignPanel({ parameters, language, onParameters, onReady }: ReviewPanelProps) {
  const c = signingCopy(language);
  const copy = signatureCopy(language);
  const text = (name: string) => String(parameters[name] ?? "");
  const windows = parameters.certificate_source === "windows";
  const [timestamp, setTimestamp] = useState(Boolean(parameters.tsa_url));
  const otherPage = typeof parameters.stamp_page === "number";
  const ready = Boolean(windows ? parameters.certificate_id : parameters.certificate_path)
    && (!timestamp || /^https?:\/\/[^/\s]+/i.test(text("tsa_url").trim()))
    && (!parameters.visible || !otherPage || (Number.isInteger(parameters.stamp_page) && Number(parameters.stamp_page) >= 1));
  useEffect(() => { onReady(ready); return () => onReady(false); }, [ready, onReady]);

  async function chooseFile() {
    const selected = await open({ multiple: false, directory: false, filters: [{ name: "PKCS#12", extensions: ["p12", "pfx"] }] });
    if (typeof selected === "string") onParameters({ certificate_path: selected, certificate_password: "" });
  }

  return <div className="config-form sign-panel">
    <fieldset><legend>{c.source}</legend>
      {([["file", c.fileSource], ["windows", c.windowsSource]] as const).map(([source, label]) => <label key={source} className="batch-check"><input type="radio" name="sign-source" checked={windows === (source === "windows")} onChange={() => onParameters({ certificate_source: source, certificate_password: "" })} /><span>{label}</span></label>)}
      {windows
        ? <WindowsCertificates value={text("certificate_id")} onChange={(certificate_id) => onParameters({ certificate_id })} language={language} />
        : <><button type="button" className="secondary-button" onClick={() => void chooseFile()}><FileSignature size={16} aria-hidden="true" />{text("certificate_path").split(/[\\/]/).pop() || c.chooseFile}</button>
          <label className="batch-field"><span>{c.filePassword}</span><input type="password" value={text("certificate_password")} autoComplete="off" spellCheck={false} onChange={(event) => onParameters({ certificate_password: event.target.value })} /><small>{c.passwordHint}</small></label></>}
    </fieldset>

    <fieldset><legend>{c.visible}</legend>
      <label className="batch-check"><input type="checkbox" checked={parameters.visible === true} onChange={(event) => onParameters({ visible: event.target.checked })} /><span><strong>{c.visible}</strong><small>{c.visibleHint}</small></span></label>
      {parameters.visible === true && <div className="sign-panel-row">
        <label className="batch-field"><span>{c.page}</span><select value={otherPage ? "number" : text("stamp_page")} onChange={(event) => onParameters({ stamp_page: event.target.value === "number" ? 1 : event.target.value })}><option value="first">{c.first}</option><option value="last">{c.last}</option><option value="number">{c.number}</option></select></label>
        {otherPage && <label className="batch-field"><span>{c.pageNumber}</span><input type="number" min={1} step={1} value={Number(parameters.stamp_page) || ""} onChange={(event) => onParameters({ stamp_page: Number(event.target.value) })} /></label>}
        <label className="batch-field"><span>{c.corner}</span><select value={text("stamp_corner")} onChange={(event) => onParameters({ stamp_corner: event.target.value })}><option value="bottom_right">{c.bottomRight}</option><option value="bottom_left">{c.bottomLeft}</option><option value="top_right">{c.topRight}</option><option value="top_left">{c.topLeft}</option></select></label>
      </div>}
    </fieldset>

    <details><summary>{c.details}</summary><div className="sign-panel-row">
      <label className="batch-field"><span>{c.reason}</span><input value={text("signature_reason")} maxLength={200} onChange={(event) => onParameters({ signature_reason: event.target.value })} /></label>
      <label className="batch-field"><span>{c.place}</span><input value={text("signature_location")} maxLength={200} onChange={(event) => onParameters({ signature_location: event.target.value })} /></label>
    </div></details>

    <div className="sign-panel-group">
      <label className="batch-check"><input type="checkbox" checked={timestamp} onChange={(event) => { setTimestamp(event.target.checked); if (!event.target.checked) onParameters({ tsa_url: "" }); }} /><span><strong>{c.timestamp}</strong><small>{c.timestampHint}</small></span></label>
      {timestamp && <label className="batch-field"><span>{c.timestampUrl}</span><input type="url" value={text("tsa_url")} placeholder="https://" spellCheck={false} onChange={(event) => onParameters({ tsa_url: event.target.value })} /><small>{c.timestampAdvice}</small></label>}
      {timestamp && /^\s*http:/i.test(text("tsa_url")) && <p className="certificate-caution" role="note">{copy.tsaHttp}</p>}
    </div>
    <p className="certificate-note">{c.copies}</p>
  </div>;
}
