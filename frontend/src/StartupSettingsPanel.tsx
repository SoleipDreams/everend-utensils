import { useEffect, useState } from "react";
import { LoaderCircle, MonitorCog } from "lucide-react";
import { getStartupStatus, setStartupEnabled } from "./bridge";
import type { Language } from "./i18n";

type StartupStatus = { supported: boolean; enabled: boolean; explanation?: string | null };

export default function StartupSettingsPanel({ language }: { language: Language }) {
  const spanish = language === "es";
  const [status, setStatus] = useState<StartupStatus | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void getStartupStatus().then((value) => { if (active) setStatus(value); }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : String(reason));
    });
    return () => { active = false; };
  }, []);

  async function toggle(enabled: boolean) {
    setSaving(true);
    setError(null);
    try {
      setStatus(await setStartupEnabled(enabled));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="settings-group">
      <div className="settings-group-heading"><span className="settings-icon"><MonitorCog size={17} /></span><span><strong>{spanish ? "Inicio de Windows" : "Windows startup"}</strong><small>{spanish ? "Puedes abrir Everend Utensils automáticamente al iniciar sesión." : "Start Everend Utensils automatically when you sign in."}</small></span></div>
      <label className="subfolder-option"><span><strong>{spanish ? "Iniciar minimizada en la bandeja" : "Start minimized to the tray"}</strong><small>{status?.explanation || (spanish ? "La ventana aparecerá en la bandeja del sistema." : "The window will appear in the system tray.")}</small></span><input type="checkbox" checked={status?.enabled || false} disabled={!status?.supported || saving || !status} onChange={(event) => void toggle(event.target.checked)} /></label>
      {saving && <p className="settings-loading"><LoaderCircle size={13} className="spin" /> {spanish ? "Guardando preferencia…" : "Saving preference…"}</p>}
      {error && <p className="settings-error" role="alert">{error}</p>}
    </div>
  );
}
