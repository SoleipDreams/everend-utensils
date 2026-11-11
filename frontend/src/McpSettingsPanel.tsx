import { useCallback, useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { Check, Clipboard, FolderPlus, LoaderCircle, RefreshCw, Trash2, X } from "lucide-react";
import { requestBridge } from "./bridge";
import type { Language } from "./i18n";

type MCPSettings = {
  http_enabled: boolean;
  port: number;
  running: boolean;
  endpoint: string;
  stdio_available: boolean;
  tool_count: number;
  stdio_config: string;
  last_error?: string | null;
};

type ApprovedFolder = { id: string; path: string; created_at?: string };
type Job = {
  id: string;
  operation_id: string;
  status: string;
  progress: number;
  created_at: string;
  error?: string | null;
};

export default function McpSettingsPanel({ language, engineConnected }: { language: Language; engineConnected: boolean }) {
  const spanish = language === "es";
  const [settings, setSettings] = useState<MCPSettings | null>(null);
  const [portDraft, setPortDraft] = useState("8765");
  const [folders, setFolders] = useState<ApprovedFolder[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await requestBridge("get_mcp_settings");
      if (!response.ok || !response.mcp_settings) throw new Error(String(response.reason || "Could not load MCP status."));
      const next = response.mcp_settings as MCPSettings;
      setSettings(next);
      setPortDraft(String(next.port));
      setFolders((response.approved_folders as ApprovedFolder[] | undefined) || []);
      setJobs((response.jobs as Job[] | undefined) || []);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3500);
    return () => window.clearInterval(timer);
  }, [refresh]);

  async function save(nextEnabled: boolean) {
    if (!settings || saving) return;
    const port = Number(portDraft);
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      setError(spanish ? "El puerto debe estar entre 1024 y 65535." : "Port must be between 1024 and 65535.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const response = await requestBridge("set_mcp_settings", { http_enabled: nextEnabled, port });
      if (!response.ok || !response.mcp_settings) throw new Error(String(response.reason || "Could not update MCP service."));
      const next = response.mcp_settings as MCPSettings;
      setSettings(next);
      setPortDraft(String(next.port));
      setFolders((response.approved_folders as ApprovedFolder[] | undefined) || []);
      setJobs((response.jobs as Job[] | undefined) || []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      await refresh();
    } finally {
      setSaving(false);
    }
  }

  async function addFolder() {
    const selected = await open({
      directory: true,
      multiple: false,
      title: spanish ? "Autorizar una carpeta para MCP" : "Approve a folder for MCP",
    });
    if (typeof selected !== "string") return;
    setSaving(true);
    setError(null);
    try {
      const response = await requestBridge("add_approved_folder", { path: selected });
      if (!response.ok) throw new Error(String(response.reason || "Could not approve this folder."));
      setFolders((response.folders as ApprovedFolder[] | undefined) || []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function removeFolder(folderId: string) {
    setSaving(true);
    setError(null);
    try {
      const response = await requestBridge("remove_approved_folder", { folder_id: folderId });
      if (!response.ok) throw new Error(String(response.reason || "Could not remove this folder."));
      setFolders((response.folders as ApprovedFolder[] | undefined) || []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function cancelJob(jobId: string) {
    const response = await requestBridge("cancel_operation", { request_id: jobId });
    if (!response.ok) setError(String(response.reason || "Could not cancel this job."));
    await refresh();
  }

  async function copyStdioConfig() {
    if (!settings?.stdio_config) return;
    try {
      await navigator.clipboard.writeText(settings.stdio_config);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setError(spanish ? "No se pudo copiar la configuración." : "Could not copy the configuration.");
    }
  }

  const statusLabel = !settings?.stdio_available
    ? (spanish ? "SDK MCP no instalado" : "MCP SDK not installed")
    : settings.running
      ? (spanish ? "HTTP local activo" : "Local HTTP active")
      : (spanish ? "HTTP local detenido" : "Local HTTP stopped");

  return (
    <div className="mcp-settings-panel">
      <section className="mcp-status-card">
        <div className="mcp-status-heading">
          <span className={`mcp-status-light ${settings?.running ? "is-running" : ""}`} />
          <div>
            <strong>{statusLabel}</strong>
            <small>{settings?.tool_count ?? 21} {spanish ? "herramientas por lotes y de gestión" : "batch and management tools"}</small>
          </div>
          <button className="settings-refresh" onClick={() => void refresh()} aria-label={spanish ? "Actualizar estado MCP" : "Refresh MCP status"}>
            {loading ? <LoaderCircle size={15} className="spin" /> : <RefreshCw size={15} />}
          </button>
        </div>
        <p className="mcp-engine-status"><span className={`mcp-status-light ${engineConnected ? "is-running" : ""}`} />{spanish ? "Motor de operaciones" : "Operation engine"}: {engineConnected ? (spanish ? "conectado" : "connected") : (spanish ? "desconectado" : "offline")}</p>
        {settings?.last_error && <p className="settings-error" role="alert">{settings.last_error}</p>}
      </section>

      <section className="settings-group mcp-http-section">
        <div className="settings-group-heading"><span className="settings-icon"><RefreshCw size={17} /></span><span><strong>Streamable HTTP</strong><small>{spanish ? "Endpoint MCP disponible en esta máquina." : "MCP endpoint available on this machine."}</small></span></div>
        {settings ? <>
          <label className="subfolder-option mcp-toggle-row"><span><strong>{spanish ? "Activar servidor local" : "Enable local server"}</strong><small>{spanish ? "Escucha solo en 127.0.0.1; no abre acceso remoto." : "Listens on 127.0.0.1 only; no remote access."}</small></span><input type="checkbox" checked={settings.http_enabled} disabled={saving || (!settings.stdio_available && !settings.http_enabled)} onChange={(event) => void save(event.target.checked)} /></label>
          <div className="mcp-endpoint-row"><label><span>{spanish ? "Puerto local" : "Local port"}</span><input type="number" min={1024} max={65535} value={portDraft} onChange={(event) => setPortDraft(event.target.value)} disabled={saving} /></label><button className="secondary-button" onClick={() => void save(settings.http_enabled)} disabled={saving || (Number(portDraft) === settings.port && settings.http_enabled === settings.running)}>{saving ? <LoaderCircle size={14} className="spin" /> : <Check size={14} />}{spanish ? "Aplicar" : "Apply"}</button></div>
          <div className="mcp-endpoint-value"><span>{settings.endpoint}</span><span className={settings.running ? "mcp-online-tag" : "mcp-offline-tag"}>{settings.running ? (spanish ? "Listo" : "Ready") : (spanish ? "Detenido" : "Stopped")}</span></div>
        </> : <p className="settings-loading">{spanish ? "Cargando el estado del servicio MCP…" : "Loading MCP service status…"}</p>}
      </section>

      <section className="settings-group">
        <div className="settings-group-heading"><span className="settings-icon"><FolderPlus size={17} /></span><span><strong>{spanish ? "Carpetas aprobadas" : "Approved folders"}</strong><small>{spanish ? "El MCP puede leer entradas únicamente en estas carpetas." : "MCP can read input files only from these folders."}</small></span></div>
        <button className="secondary-button mcp-add-folder" onClick={() => void addFolder()} disabled={saving}><FolderPlus size={15} />{spanish ? "Autorizar carpeta" : "Approve folder"}</button>
        {folders.length ? <div className="mcp-folder-list">{folders.map((folder) => <div className="mcp-folder-row" key={folder.id}><span title={folder.path}>{folder.path}</span><button className="settings-close" onClick={() => void removeFolder(folder.id)} disabled={saving} aria-label={`${spanish ? "Quitar" : "Remove"} ${folder.path}`}><Trash2 size={14} /></button></div>)}</div> : <p className="settings-loading mcp-empty-folders">{spanish ? "Aún no hay carpetas aprobadas. Añade una para permitir que el MCP procese archivos." : "No folders approved yet. Add one to let MCP process files."}</p>}
      </section>

      <section className="settings-group">
        <div className="settings-group-heading"><span className="settings-icon"><Clipboard size={17} /></span><span><strong>STDIO</strong><small>{spanish ? "Configuración para Claude, Codex y clientes que inician el proceso." : "Configuration for Claude, Codex, and clients that launch the process."}</small></span></div>
        {settings?.stdio_available ? <><pre className="mcp-config-snippet">{settings.stdio_config}</pre><button className="secondary-button" onClick={() => void copyStdioConfig()}>{copied ? <Check size={14} /> : <Clipboard size={14} />}{copied ? (spanish ? "Copiado" : "Copied") : (spanish ? "Copiar configuración" : "Copy configuration")}</button></> : <p className="settings-loading">{spanish ? "Instala las dependencias de la aplicación para habilitar el SDK MCP." : "Install the application dependencies to enable the MCP SDK."}</p>}
      </section>

      <section className="settings-group mcp-jobs-section">
        <div className="settings-group-heading"><span className="settings-icon"><RefreshCw size={17} /></span><span><strong>{spanish ? "Cola e historial" : "Queue and history"}</strong><small>{spanish ? "Estado compartido por la app y los clientes MCP." : "Status shared by the app and MCP clients."}</small></span></div>
        {jobs.length ? <div className="mcp-job-list">{jobs.map((job) => <article className="mcp-job-row" key={job.id}><div className="mcp-job-main"><strong>{job.operation_id}</strong><small>{job.id}</small></div><span className={`mcp-job-state state-${job.status}`}>{job.status}</span>{job.status === "running" && <div className="mcp-job-progress"><i style={{ width: `${Math.max(3, job.progress)}%` }} /></div>}{job.error && <p className="mcp-job-error">{job.error}</p>}{["queued", "running"].includes(job.status) && <button className="settings-close mcp-cancel-job" onClick={() => void cancelJob(job.id)} aria-label={spanish ? "Cancelar trabajo" : "Cancel job"}><X size={14} /></button>}</article>)}</div> : <p className="settings-loading">{spanish ? "Todavía no hay trabajos en el historial." : "There are no jobs in the history yet."}</p>}
      </section>
      {error && <p className="settings-error" role="alert">{error}</p>}
    </div>
  );
}
