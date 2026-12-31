import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { requestBridge } from "../bridge";
import type { Language } from "../i18n";
import { localizeSigningError, signingCopy } from "./signingCopy";
import "./signing.css";

export type WindowsCertificate = {
  id: string; name: string; issuer: string; valid_from: string; valid_to: string;
  status: "valid" | "expired" | "not_yet_valid";
  /** An identity card carries one certificate to sign and another only to identify the person. */
  purpose: "signature" | "general" | "authentication";
  key_place: "card" | "computer" | "unknown";
};
type CertificateList = { available: boolean; reason: string | null; certificates: WindowsCertificate[] };
type Props = { value: string; onChange: (id: string, name: string) => void; language: Language };

function day(value: string, language: Language) {
  return new Intl.DateTimeFormat(language, { dateStyle: "medium" }).format(new Date(value));
}

/** Certificates installed in Windows, which include those of a connected card or token. The list is not stored. */
export default function WindowsCertificates({ value, onChange, language }: Props) {
  const c = signingCopy(language);
  const [state, setState] = useState<{ list: CertificateList | null; loading: boolean; error: string | null }>({ list: null, loading: true, error: null });
  const latest = useRef({ value, onChange });
  latest.current = { value, onChange };
  const turn = useRef(0);

  const load = useCallback(async () => {
    const current = ++turn.current;
    setState((before) => ({ ...before, loading: true, error: null }));
    try {
      const response = await requestBridge("list_certificates");
      if (!response.ok || !response.certificate_list) throw new Error(String(response.reason || "list_certificates"));
      if (current !== turn.current) return;
      const list = response.certificate_list as CertificateList;
      setState({ list, loading: false, error: null });
      const usable = list.certificates.filter((item) => item.status === "valid");
      const chosen = usable.find((item) => item.id === latest.current.value);
      // Only an evident choice is made for the person: one certificate that is meant for signing.
      const signing = usable.filter((item) => item.purpose === "signature");
      const candidates = signing.length ? signing : usable.filter((item) => item.purpose === "general");
      if (!chosen && (latest.current.value || candidates.length === 1)) latest.current.onChange(candidates.length === 1 ? candidates[0].id : "", candidates.length === 1 ? candidates[0].name : "");
    } catch (reason) {
      if (current === turn.current) setState({ list: null, loading: false, error: reason instanceof Error ? reason.message : String(reason) });
    }
  }, []);
  useEffect(() => { void load(); return () => { turn.current += 1; }; }, [load]);

  const certificates = state.list?.certificates ?? [];
  const problem = state.error ?? (state.list && !state.list.available ? state.list.reason : null);
  const help = <ul className="certificate-help"><li>{c.helpCard}</li><li>{c.helpDriver}</li><li>{c.helpRefresh}</li><li>{c.helpFile}</li></ul>;
  return <div className="certificate-picker">
    <div className="certificate-picker-heading"><strong id="windows-certificates">{c.windowsChoose}</strong>
      <button type="button" className="secondary-button" disabled={state.loading} onClick={() => void load()}><RefreshCw size={14} aria-hidden="true" />{c.refresh}</button></div>
    <p className="certificate-note" role="status">{state.loading ? c.loading : !problem && !certificates.length ? c.none : ""}</p>
    {problem && <p className="certificate-note" role="alert">{localizeSigningError(problem, language)}</p>}
    {certificates.length > 0 && <div className="certificate-list" role="radiogroup" aria-labelledby="windows-certificates">
      {certificates.map((item) => {
        const usable = item.status === "valid";
        const validity = (usable ? c.validUntil : item.status === "expired" ? c.expired : c.notYet).replace("{date}", day(item.status === "not_yet_valid" ? item.valid_from : item.valid_to, language));
        return <label key={item.id} className={`certificate-option ${usable ? "" : "disabled"}`}>
          <input type="radio" name="windows-certificate" checked={value === item.id} disabled={!usable} onChange={() => onChange(item.id, item.name)} />
          <span><strong>{item.name}</strong><small>{c.issuedBy.replace("{issuer}", item.issuer)}</small><small>{validity}{item.key_place === "card" ? ` · ${c.inCard}` : ""}</small>
            {item.purpose === "authentication" && <small className="certificate-caution">{c.toIdentify}</small>}</span>
        </label>;
      })}
    </div>}
    {!state.loading && state.list?.available !== false && (certificates.length ? <details><summary>{c.helpTitle}</summary>{help}</details> : help)}
    <p className="certificate-note">{c.pin}</p>
  </div>;
}
