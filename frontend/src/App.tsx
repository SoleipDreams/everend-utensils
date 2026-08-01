import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open } from "@tauri-apps/plugin-dialog";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CircleAlert,
  CircleCheck,
  FileInput,
  FileText,
  FolderOpen,
  Github,
  Heart,
  Layers3,
  LoaderCircle,
  Play,
  RotateCcw,
  Settings2,
  Sparkles,
  Square,
  Terminal,
  X,
  Globe2,
  Palette,
  Sun,
  Moon,
  Wrench,
  ExternalLink,
} from "lucide-react";
import { audioDependencies, cancelOperation, createRequestId, engineDiagnostics, installAudioDependencies, openExternal, openPath, requestBridge, startOperation } from "./bridge";
import type { AudioDependency, BridgeEvent, EngineDiagnostics, ImageFormat, OutputSettings, Tool } from "./types";
import { getParameterLabel, getToolCopy, getTranslation, isLanguage, languageOptions, localizeError, type Language } from "./i18n";

type Mode = "automatic" | "directed";
type Stage = "dashboard" | "tools" | "config" | "processing" | "results" | "editor";
type EngineState = "connecting" | "online" | "offline";
type VisualStyle = "serene" | "contrast" | "mono";
type Theme = "light" | "dark";
const isTauriRuntime = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
const INTRO_MIN_DURATION = 2400;
const repositoryUrl = "https://github.com/SoleipDreams/everend-utensils";
const donationUrl = "https://ko-fi.com/heinzdbv";
const PDFEditor = lazy(() => import("./editor/PDFEditor"));

const brandMenuCopy: Record<Language, { eyebrow: string; title: string; description: string; repository: string; repositoryDescription: string; donate: string; donateDescription: string; openError: string }> = {
  en: { eyebrow: "EVEREND UTENSILS", title: "Project links", description: "Explore the source code or help keep the project growing.", repository: "GitHub repository", repositoryDescription: "View the source code and project updates", donate: "Support the project", donateDescription: "Make a donation through Ko-fi", openError: "The link could not be opened in your browser." },
  es: { eyebrow: "EVEREND UTENSILS", title: "Enlaces del proyecto", description: "Explora el código fuente o ayúdame a seguir mejorando el proyecto.", repository: "Repositorio en GitHub", repositoryDescription: "Consulta el código y las novedades del proyecto", donate: "Apoyar el proyecto", donateDescription: "Haz una donación a través de Ko-fi", openError: "No se pudo abrir el enlace en tu navegador." },
  fr: { eyebrow: "EVEREND UTENSILS", title: "Liens du projet", description: "Explorez le code source ou soutenez le développement du projet.", repository: "Dépôt GitHub", repositoryDescription: "Consultez le code source et les nouveautés", donate: "Soutenir le projet", donateDescription: "Faites un don via Ko-fi", openError: "Impossible d’ouvrir le lien dans votre navigateur." },
  de: { eyebrow: "EVEREND UTENSILS", title: "Projektlinks", description: "Entdecke den Quellcode oder unterstütze die Weiterentwicklung.", repository: "GitHub-Repository", repositoryDescription: "Quellcode und Projektupdates ansehen", donate: "Projekt unterstützen", donateDescription: "Über Ko-fi spenden", openError: "Der Link konnte nicht im Browser geöffnet werden." },
  pt: { eyebrow: "EVEREND UTENSILS", title: "Links do projeto", description: "Explore o código-fonte ou ajude o projeto a continuar crescendo.", repository: "Repositório no GitHub", repositoryDescription: "Veja o código-fonte e as novidades do projeto", donate: "Apoiar o projeto", donateDescription: "Faça uma doação pelo Ko-fi", openError: "Não foi possível abrir o link no navegador." },
  it: { eyebrow: "EVEREND UTENSILS", title: "Link del progetto", description: "Esplora il codice sorgente o sostieni lo sviluppo del progetto.", repository: "Repository GitHub", repositoryDescription: "Consulta il codice sorgente e gli aggiornamenti", donate: "Sostieni il progetto", donateDescription: "Fai una donazione tramite Ko-fi", openError: "Impossibile aprire il link nel browser." },
  zh: { eyebrow: "EVEREND UTENSILS", title: "项目链接", description: "查看源代码或支持项目持续发展。", repository: "GitHub 仓库", repositoryDescription: "查看源代码和项目更新", donate: "支持项目", donateDescription: "通过 Ko-fi 捐赠", openError: "无法在浏览器中打开链接。" },
  ja: { eyebrow: "EVEREND UTENSILS", title: "プロジェクトリンク", description: "ソースコードを見る、またはプロジェクトの継続を支援できます。", repository: "GitHub リポジトリ", repositoryDescription: "ソースコードと更新情報を見る", donate: "プロジェクトを支援", donateDescription: "Ko-fi から寄付する", openError: "ブラウザーでリンクを開けませんでした。" },
  ko: { eyebrow: "EVEREND UTENSILS", title: "프로젝트 링크", description: "소스 코드를 살펴보거나 프로젝트의 성장을 후원하세요.", repository: "GitHub 저장소", repositoryDescription: "소스 코드와 프로젝트 업데이트 보기", donate: "프로젝트 후원", donateDescription: "Ko-fi를 통해 기부하기", openError: "브라우저에서 링크를 열 수 없습니다." },
  ru: { eyebrow: "EVEREND UTENSILS", title: "Ссылки проекта", description: "Изучите исходный код или поддержите развитие проекта.", repository: "Репозиторий GitHub", repositoryDescription: "Исходный код и обновления проекта", donate: "Поддержать проект", donateDescription: "Сделать пожертвование через Ko-fi", openError: "Не удалось открыть ссылку в браузере." },
};

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

function defaultParameters(tool: Tool, imageFormats: ImageFormat[], language: Language): Record<string, unknown> {
  switch (tool.operation_id) {
    case "split_pdf": return { pages_per_file: 1 };
    case "add_watermark": return { watermark_text: "" };
    case "resize_image": return { width: 800, height: 600 };
    case "compress_image": return { quality: 85 };
    case "crop_image": return { x: 0, y: 0, width: 400, height: 300 };
    case "convert_format": return { format: imageFormats[0]?.format || "PNG", extension: imageFormats[0]?.extension || ".png" };
    case "audio_to_text": return { language, model: "base" };
    default: return {};
  }
}

function compatible(tool: Tool, paths: string[]): boolean {
  if (paths.length < tool.min_files) return false;
  if (tool.max_files !== null && paths.length > tool.max_files) return false;
  return paths.every((path) => tool.extensions.includes(`.${path.split(".").pop()?.toLowerCase()}`));
}

function App() {
  const [mode, setMode] = useState<Mode>("automatic");
  const [language, setLanguage] = useState<Language>(() => {
    const stored = window.localStorage.getItem("everend-language");
    return isLanguage(stored) ? stored : "en";
  });
  const [visualStyle, setVisualStyle] = useState<VisualStyle>(() => {
    const stored = window.localStorage.getItem("everend-visual-style");
    return stored === "contrast" || stored === "mono" ? stored : "serene";
  });
  const [theme, setTheme] = useState<Theme>(() => window.localStorage.getItem("everend-theme") === "dark" ? "dark" : "light");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [brandMenuOpen, setBrandMenuOpen] = useState(false);
  const [stage, setStage] = useState<Stage>("dashboard");
  const [tools, setTools] = useState<Tool[]>([]);
  const [directedCategory, setDirectedCategory] = useState("");
  const [imageFormats, setImageFormats] = useState<ImageFormat[]>([]);
  const [outputSettings, setOutputSettings] = useState<OutputSettings | null>(null);
  const [savingOutputSettings, setSavingOutputSettings] = useState(false);
  const [outputSettingsError, setOutputSettingsError] = useState<string | null>(null);
  const [compatibleTools, setCompatibleTools] = useState<Tool[]>([]);
  const [selectedTool, setSelectedTool] = useState<Tool | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<string[]>([]);
  const [parameters, setParameters] = useState<Record<string, unknown>>({});
  const [outputs, setOutputs] = useState<string[]>([]);
  const [progress, setProgress] = useState(0);
  const [consoleLines, setConsoleLines] = useState<string[]>([]);
  const [consoleVisible, setConsoleVisible] = useState(false);
  const [loading, setLoading] = useState(true);
  const [introVisible, setIntroVisible] = useState(true);
  const [introLeaving, setIntroLeaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [engineState, setEngineState] = useState<EngineState>("connecting");
  const [diagnostics, setDiagnostics] = useState<EngineDiagnostics | null>(null);
  const [audioDependencyState, setAudioDependencyState] = useState<{ ok: boolean; dependencies: AudioDependency[]; installable: boolean } | null>(null);
  const [checkingAudioDependencies, setCheckingAudioDependencies] = useState(false);
  const [installingAudioDependencies, setInstallingAudioDependencies] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const activeRequestId = useRef<string | null>(null);
  const introStartedAt = useRef(performance.now());
  const introDismissed = useRef(false);
  const languageRef = useRef(language);
  const t = (key: Parameters<typeof getTranslation>[1]) => getTranslation(language, key);
  const toolCopy = (tool: Tool) => getToolCopy(tool, language);

  useEffect(() => {
    languageRef.current = language;
    document.documentElement.lang = language;
  }, [language]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.visualStyle = visualStyle;
    window.localStorage.setItem("everend-language", language);
    window.localStorage.setItem("everend-visual-style", visualStyle);
    window.localStorage.setItem("everend-theme", theme);
  }, [language, theme, visualStyle]);

  useEffect(() => {
    if (!settingsOpen && !brandMenuOpen) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSettingsOpen(false);
        setBrandMenuOpen(false);
      }
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [brandMenuOpen, settingsOpen]);

  const loadTools = useCallback(async () => {
    setLoading(true);
    setEngineState("connecting");
    setDiagnostics(null);
    setError(null);
    try {
      const [response, formatsResponse, outputSettingsResponse, audioResponse] = await Promise.all([
        requestBridge("list_tools"),
        requestBridge("list_image_formats"),
        requestBridge("get_output_settings"),
        audioDependencies(),
      ]);
      if (!response.ok || !response.tools?.length) {
        throw new Error(String(response.reason || getTranslation(languageRef.current, "errorBridgeCatalog")));
      }
      const audioAvailable = response.tools.some((tool) => tool.operation_id === "audio_to_text");
      if (response.tools.length < 15 || !audioAvailable) {
        throw new Error(`${getTranslation(languageRef.current, "errorIncompleteCatalog")} (${response.tools.length} ${getTranslation(languageRef.current, "tools")}).`);
      }
      if (!formatsResponse.ok || !formatsResponse.formats?.length) {
        throw new Error(getTranslation(languageRef.current, "errorImageFormats"));
      }
      if (!outputSettingsResponse.ok || !outputSettingsResponse.output_settings) {
        throw new Error(String(outputSettingsResponse.reason || "No se pudo cargar la configuración de salida."));
      }
      if (!audioResponse.dependencies) {
        throw new Error(String(audioResponse.reason || "No se pudo comprobar la instalación de audio."));
      }
      setTools(response.tools);
      setImageFormats(formatsResponse.formats);
      setOutputSettings(outputSettingsResponse.output_settings);
      setAudioDependencyState({ ok: Boolean(audioResponse.ok), dependencies: audioResponse.dependencies, installable: audioResponse.installable !== false });
      setEngineState("online");
    } catch (reason) {
      setTools([]);
      setImageFormats([]);
      setOutputSettings(null);
      setEngineState("offline");
      const diagnosis = await engineDiagnostics().catch(() => null);
      setDiagnostics(diagnosis);
      const detail = diagnosis?.message || String(reason);
      setError(`${getTranslation(languageRef.current, "errorConnect")} ${localizeError(detail, languageRef.current)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  async function refreshAudioDependencies() {
    setCheckingAudioDependencies(true);
    try {
      const response = await audioDependencies();
      if (!response.dependencies) throw new Error(String(response.reason || "No se pudo comprobar la instalación de audio."));
      setAudioDependencyState({ ok: Boolean(response.ok), dependencies: response.dependencies, installable: response.installable !== false });
    } catch (checkError) {
      setError(localizeError(checkError instanceof Error ? checkError.message : "No se pudo comprobar la instalación de audio.", language));
    } finally {
      setCheckingAudioDependencies(false);
    }
  }

  async function installAudio() {
    setInstallingAudioDependencies(true);
    setError(null);
    try {
      const response = await installAudioDependencies();
      if (!response.ok || !response.dependencies) throw new Error(String(response.reason || "No se pudieron instalar las dependencias de audio."));
      setAudioDependencyState({ ok: true, dependencies: response.dependencies, installable: response.installable !== false });
    } catch (installError) {
      setError(localizeError(installError instanceof Error ? installError.message : "No se pudieron instalar las dependencias de audio.", language));
      await refreshAudioDependencies();
    } finally {
      setInstallingAudioDependencies(false);
    }
  }

  useEffect(() => {
    if (!isTauriRuntime) {
      setEngineState("offline");
      setError(t("errorTauriOnly"));
      setLoading(false);
      return;
    }
    void loadTools();
  }, [loadTools]);

  useEffect(() => {
    if (loading || introDismissed.current) return;
    const remaining = Math.max(0, INTRO_MIN_DURATION - (performance.now() - introStartedAt.current));
    let removeTimer: number | undefined;
    const leaveTimer = window.setTimeout(() => {
      setIntroLeaving(true);
      removeTimer = window.setTimeout(() => {
        introDismissed.current = true;
        setIntroVisible(false);
      }, 520);
    }, remaining);
    return () => {
      window.clearTimeout(leaveTimer);
      if (removeTimer !== undefined) window.clearTimeout(removeTimer);
    };
  }, [loading]);

  const acceptForTool = useCallback(async (tool: Tool, paths: string[]) => {
    setError(null);
    setLoading(true);
    try {
      const validation = await requestBridge("validate_files", { operation_id: tool.operation_id, input_files: paths, check_exists: true });
      if (!validation.ok) throw new Error(String(validation.reason || t("errorIncompatible")));
      setSelectedTool(tool);
      setSelectedFiles(paths);
      if (tool.execution_mode === "editor") {
        setStage("editor");
        return;
      }
      setParameters(defaultParameters(tool, imageFormats, language));
      setStage("config");
    } catch (validationError) {
      setError(localizeError(validationError instanceof Error ? validationError.message : t("errorValidate"), language));
    } finally {
      setLoading(false);
    }
  }, [imageFormats, language]);

  const handleFiles = useCallback(async (paths: string[]) => {
    if (engineState !== "online") {
      setError(t("errorEngine"));
      return;
    }
    const cleanPaths = Array.from(new Set(paths.filter(Boolean)));
    if (!cleanPaths.length) return;
    setError(null);
    setOutputs([]);
    if (mode === "directed" && selectedTool) {
      await acceptForTool(selectedTool, cleanPaths);
      return;
    }
    const matches = tools.filter((tool) => compatible(tool, cleanPaths));
    setSelectedFiles(cleanPaths);
    setCompatibleTools(matches);
    setStage("tools");
    if (!matches.length) setError(t("errorNoCompatible"));
  }, [acceptForTool, engineState, mode, selectedTool, tools, language]);

  const handleFilesRef = useRef(handleFiles);
  handleFilesRef.current = handleFiles;

  useEffect(() => {
    if (!isTauriRuntime) return;
    let unlisten: (() => void) | undefined;
    let active = true;
    getCurrentWindow().onDragDropEvent((event) => {
      if (event.payload.type === "enter" || event.payload.type === "over") setDragging(true);
      if (event.payload.type === "leave") setDragging(false);
      if (event.payload.type === "drop") { setDragging(false); void handleFilesRef.current(event.payload.paths); }
    }).then((cleanup) => { if (active) unlisten = cleanup; else cleanup(); });
    return () => { active = false; unlisten?.(); };
  }, []);

  useEffect(() => {
    if (!isTauriRuntime) return;
    let unlisten: (() => void) | undefined;
    let active = true;
    listen<BridgeEvent>("bridge-event", ({ payload }) => {
      if (payload.id !== activeRequestId.current) return;
      if (payload.type === "progress") setProgress(Number(payload.value || 0));
      if (payload.type === "console") setConsoleLines((current) => [...current, String(payload.message || payload.reason || "")].filter(Boolean).slice(-200));
      if (payload.type === "error") { setRunning(false); setStage("config"); setError(localizeError(payload.reason || getTranslation(languageRef.current, "errorOperation"), languageRef.current)); }
      if (payload.type === "result" && payload.ok) { setRunning(false); setProgress(100); setOutputs(payload.output_files || []); setStage("results"); }
    }).then((cleanup) => { if (active) unlisten = cleanup; else cleanup(); });
    return () => { active = false; unlisten?.(); };
  }, []);

  const displayedTools = mode === "directed" && stage === "dashboard" && !selectedTool ? tools : compatibleTools;
  const categories = useMemo(() => Array.from(new Set(displayedTools.map((tool) => tool.category))), [displayedTools]);
  const activeDirectedCategory = categories.includes(directedCategory) ? directedCategory : (categories[0] || "");
  const expandsDropZone = stage === "dashboard" && engineState === "online" && (mode === "automatic" || Boolean(selectedTool));
  const categoryLabel = (category: string) => {
    const sourceTool = displayedTools.find((tool) => tool.category === category) || tools.find((tool) => tool.category === category);
    return sourceTool ? getToolCopy(sourceTool, language).category : category;
  };
  const toolCountLabel = (count: number) => `${count} ${t("available")}`;

  function chooseMode(nextMode: Mode) {
    setMode(nextMode); setStage("dashboard"); setSelectedTool(null); setSelectedFiles([]); setCompatibleTools([]); setDirectedCategory(""); setError(null);
  }

  async function saveOutputSettings(nextSettings: OutputSettings) {
    setSavingOutputSettings(true);
    setOutputSettingsError(null);
    try {
      const result = await requestBridge("set_output_settings", nextSettings);
      if (!result.ok || !result.output_settings) {
        throw new Error(String(result.reason || "No se pudo guardar la configuración de salida."));
      }
      setOutputSettings(result.output_settings);
    } catch (saveError) {
      setOutputSettingsError(localizeError(saveError instanceof Error ? saveError.message : "No se pudo guardar la configuración de salida.", language));
    } finally {
      setSavingOutputSettings(false);
    }
  }

  async function chooseOutputFolder() {
    if (!outputSettings || savingOutputSettings) return;
    const selected = await open({
      directory: true,
      multiple: false,
      title: language === "es" ? "Elige la carpeta de resultados" : "Choose output folder",
      defaultPath: outputSettings.output_folder,
    });
    if (typeof selected === "string") {
      await saveOutputSettings({ ...outputSettings, output_folder: selected });
    }
  }

  async function pickFiles() {
    if (engineState !== "online") return;
    const selected = await open({ multiple: true, directory: false, title: t("chooseFilesDialog") });
    const paths = selected ? (Array.isArray(selected) ? selected : [selected]) : [];
    await handleFiles(paths);
  }

  function chooseTool(tool: Tool) {
    if (mode === "automatic") void acceptForTool(tool, selectedFiles);
    else { setSelectedTool(tool); setError(null); }
  }

  function updateParameter(name: string, value: unknown) { setParameters((current) => ({ ...current, [name]: value })); }

  async function runOperation() {
    if (!selectedTool || engineState !== "online") return;
    if (selectedTool.operation_id === "audio_to_text" && !audioDependencyState?.ok) {
      setError(language === "es" ? "Instala Whisper y FFmpeg antes de continuar." : "Install Whisper and FFmpeg before continuing.");
      return;
    }
    if (selectedTool.operation_id === "add_watermark" && !String(parameters.watermark_text || "").trim()) { setError(t("errorWatermark")); return; }
    const requestId = createRequestId("run_operation");
    activeRequestId.current = requestId; setError(null); setProgress(0); setConsoleLines([]); setConsoleVisible(false); setRunning(true); setStage("processing");
    try {
      const accepted = await startOperation(requestId, selectedTool, selectedFiles, parameters);
      if (!accepted.ok) throw new Error(String(accepted.reason || t("errorStart")));
    } catch (operationError) {
      setRunning(false); setStage("config"); setError(localizeError(operationError instanceof Error ? operationError.message : t("errorStart"), language));
    }
  }

  async function cancelRunningOperation() {
    if (!activeRequestId.current) return;
    try { await cancelOperation(activeRequestId.current); setError(t("errorCancelRequested")); }
    catch (cancelError) { setError(localizeError(cancelError instanceof Error ? cancelError.message : t("errorCancel"), language)); }
  }

  function resetFlow() {
    setStage("dashboard"); setSelectedFiles([]); setSelectedTool(null); setCompatibleTools([]); setOutputs([]); setParameters({}); setProgress(0); setConsoleLines([]); setConsoleVisible(false); setError(null);
  }

  async function openOutput(path: string) {
    try { await openPath(path); } catch (openError) { setError(localizeError(openError instanceof Error ? openError.message : t("errorOpen"), language)); }
  }

  async function handleExternalLink(event: MouseEvent<HTMLAnchorElement>, url: string) {
    setBrandMenuOpen(false);
    if (!isTauriRuntime) return;
    event.preventDefault();
    try {
      await openExternal(url);
    } catch {
      setError(brandMenuCopy[language].openError);
    }
  }

  const renderParameter = (name: string) => {
    const value = parameters[name] ?? "";
    if (name === "watermark_text") return <input aria-label={getParameterLabel(name, language)} value={String(value)} placeholder={t("exampleWatermark")} onChange={(event) => updateParameter(name, event.target.value)} />;
    if (name === "language") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => updateParameter(name, event.target.value)}>{languageOptions.map((option) => <option value={option.value} key={option.value}>{option.nativeLabel}</option>)}</select>;
    if (name === "format") return <select value={String(value)} onChange={(event) => { const selected = imageFormats.find((format) => format.format === event.target.value); updateParameter("format", event.target.value); updateParameter("extension", selected?.extension || ".png"); }}>{imageFormats.map((format) => <option value={format.format} key={format.format}>{format.label}</option>)}</select>;
    const min = name === "quality" ? 1 : name === "pages_per_file" ? 1 : 0;
    const max = name === "quality" ? 100 : 10000;
    return <input aria-label={getParameterLabel(name, language)} type="number" min={min} max={max} value={Number(value)} onChange={(event) => updateParameter(name, Number(event.target.value))} />;
  };

  const audioCopy = language === "es"
    ? { eyebrow: "COMPROBADOR DE AUDIO", title: "Dependencias listas para transcribir", description: "Comprueba el entorno y habilita la transcripción cuando todo esté preparado.", installed: "Instalado", missing: "Falta instalar", install: "Instalar dependencias", installing: "Instalando…", refresh: "Comprobar de nuevo", ready: "Whisper y FFmpeg ya están instalados.", unavailable: "Este entorno no permite instalar dependencias automáticamente." }
    : { eyebrow: "AUDIO CHECK", title: "Dependencies ready for transcription", description: "Check the environment and enable transcription when everything is ready.", installed: "Installed", missing: "Not installed", install: "Install dependencies", installing: "Installing…", refresh: "Check again", ready: "Whisper and FFmpeg are already installed.", unavailable: "This environment cannot install dependencies automatically." };

  const audioReady = selectedTool?.operation_id !== "audio_to_text" || audioDependencyState?.ok === true;

  if (stage === "editor" && selectedFiles[0]) {
    return <Suspense fallback={<main className="app-shell"><section className="workspace-card processing-card"><LoaderCircle size={28} className="spin" /><h2>{language === "es" ? "Cargando editor PDF..." : "Loading PDF editor..."}</h2></section></main>}><PDFEditor path={selectedFiles[0]} language={language} onClose={resetFlow} /></Suspense>;
  }

  return (
    <main className={`app-shell ${dragging ? "is-dragging" : ""} ${expandsDropZone ? "expanded-drop-workspace" : ""}`}>
      {introVisible && <div className={`intro-screen ${introLeaving ? "is-leaving" : ""}`} role="status" aria-live="polite" aria-label={language === "es" ? "Cargando Everend Utensils" : "Loading Everend Utensils"}>
        <div className="intro-content">
          <div className="intro-orbit"><div className="intro-logo"><img src="/everend-utensils.ico" alt="" /></div></div>
          <p className="intro-brand">EVEREND UTENSILS</p>
          <p className="intro-message">{language === "es" ? "Preparando tu espacio de trabajo" : "Preparing your workspace"}</p>
          <div className="intro-progress" aria-hidden="true"><span /></div>
        </div>
      </div>}
      <header className="topbar"><button className="brand-lockup" onClick={() => { setSettingsOpen(false); setBrandMenuOpen(true); }} aria-label={brandMenuCopy[language].title} aria-haspopup="dialog" aria-expanded={brandMenuOpen}><span className="brand-mark"><img src="/everend-utensils.ico" alt="" /></span><span><span className="eyebrow">EVEREND</span><span className="brand-name">Utensils</span></span></button><div className="topbar-actions"><div className="mode-toolbar" aria-label={t("workMode")}><button className={mode === "automatic" ? "active" : ""} onClick={() => chooseMode("automatic")}><Sparkles size={17} />{t("automatic")}</button><button className={mode === "directed" ? "active" : ""} onClick={() => chooseMode("directed")}><Wrench size={17} />{t("directed")}</button></div><div className="connection-state"><span className={`status-dot ${engineState === "online" ? "online" : "offline"}`} />{engineState === "connecting" ? t("connecting") : engineState === "online" ? t("online") : t("offline")}</div><button className="settings-button" onClick={() => { setBrandMenuOpen(false); setSettingsOpen(true); }} aria-label={t("settings")} aria-haspopup="dialog" aria-expanded={settingsOpen}><Settings2 size={17} /><span>{t("settings")}</span></button></div></header>
      <div className="app-body">
      {error && <div className="error-banner"><CircleAlert size={18} /><span>{error}</span><button onClick={() => setError(null)}>{t("dismiss")}</button></div>}

      {brandMenuOpen && <div className="settings-backdrop" role="presentation" onMouseDown={() => setBrandMenuOpen(false)}><section className="brand-menu-modal" role="dialog" aria-modal="true" aria-labelledby="brand-menu-title" onMouseDown={(event) => event.stopPropagation()}><div className="settings-header brand-menu-header"><div><p className="eyebrow">{brandMenuCopy[language].eyebrow}</p><h2 id="brand-menu-title">{brandMenuCopy[language].title}</h2><p>{brandMenuCopy[language].description}</p></div><button className="settings-close" onClick={() => setBrandMenuOpen(false)} aria-label={t("close")}><X size={18} /></button></div><div className="brand-menu-links"><a className="brand-menu-link" href={repositoryUrl} target="_blank" rel="noreferrer" onClick={(event) => void handleExternalLink(event, repositoryUrl)}><span className="brand-link-icon github-icon"><Github size={21} /></span><span><strong>{brandMenuCopy[language].repository}</strong><small>{brandMenuCopy[language].repositoryDescription}</small></span><ExternalLink size={16} /></a><a className="brand-menu-link donation-link" href={donationUrl} target="_blank" rel="noreferrer" onClick={(event) => void handleExternalLink(event, donationUrl)}><span className="brand-link-icon donation-icon"><Heart size={21} /></span><span><strong>{brandMenuCopy[language].donate}</strong><small>{brandMenuCopy[language].donateDescription}</small></span><ExternalLink size={16} /></a></div><p className="license-notice">GNU AGPL v3 · {language === "es" ? "Sin garantia. El codigo fuente completo esta disponible en el repositorio." : "No warranty. Complete source code is available in the repository."}</p></section></div>}

      {settingsOpen && <div className="settings-backdrop" role="presentation" onMouseDown={() => setSettingsOpen(false)}><section className="settings-modal" role="dialog" aria-modal="true" aria-labelledby="settings-title" onMouseDown={(event) => event.stopPropagation()}><div className="settings-header"><div><p className="eyebrow">{t("preferences")}</p><h2 id="settings-title">{t("settingsTitle")}</h2><p>{t("settingsDescription")}</p></div><button className="settings-close" onClick={() => setSettingsOpen(false)} aria-label={t("close")}><X size={18} /></button></div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Globe2 size={17} /></span><span><strong>{t("language")}</strong><small>{t("languageDescription")}</small></span></div><label className="language-select-wrap"><span className="sr-only">{t("language")}</span><select className="language-select" aria-label={t("language")} value={language} onChange={(event) => setLanguage(event.target.value as Language)}>{languageOptions.map((option) => <option value={option.value} key={option.value}>{option.nativeLabel} · {option.label}</option>)}</select></label></div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Palette size={17} /></span><span><strong>{t("visualStyle")}</strong><small>{t("visualStyleDescription")}</small></span></div><div className="settings-options"><button className={`preference-option ${visualStyle === "serene" ? "selected" : ""}`} onClick={() => setVisualStyle("serene")}><span><strong>{t("serene")}</strong><small>{t("sereneDescription")}</small></span>{visualStyle === "serene" && <Check size={16} />}</button><button className={`preference-option ${visualStyle === "contrast" ? "selected" : ""}`} onClick={() => setVisualStyle("contrast")}><span><strong>{t("contrast")}</strong><small>{t("contrastDescription")}</small></span>{visualStyle === "contrast" && <Check size={16} />}</button><button className={`preference-option ${visualStyle === "mono" ? "selected" : ""}`} onClick={() => setVisualStyle("mono")}><span><strong>{t("mono")}</strong><small>{t("monoDescription")}</small></span>{visualStyle === "mono" && <Check size={16} />}</button></div></div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><FolderOpen size={17} /></span><span><strong>{language === "es" ? "Resultados" : "Results"}</strong><small>{language === "es" ? "Define dónde se guardan los archivos procesados." : "Choose where processed files are saved."}</small></span></div>{outputSettings ? <><div className="output-folder-control"><span className="output-folder-path" title={outputSettings.output_folder}>{outputSettings.output_folder}</span><button className="secondary-button" onClick={() => void chooseOutputFolder()} disabled={savingOutputSettings}>{language === "es" ? "Cambiar" : "Change"}</button></div><label className="subfolder-option"><span><strong>{language === "es" ? "Crear subcarpetas por tipo" : "Create subfolders by type"}</strong><small>{language === "es" ? "Organiza los resultados en PDFs, Images, Texts y Words." : "Organizes results into PDFs, Images, Texts, and Words."}</small></span><input type="checkbox" checked={outputSettings.create_subfolders} disabled={savingOutputSettings} onChange={(event) => void saveOutputSettings({ ...outputSettings, create_subfolders: event.target.checked })} /></label>{outputSettingsError && <p className="settings-error" role="alert">{outputSettingsError}</p>}</> : <p className="settings-loading">{language === "es" ? "Conecta el motor para configurar los resultados." : "Connect the engine to configure results."}</p>}</div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Sun size={17} /></span><span><strong>{t("theme")}</strong><small>{t("themeDescription")}</small></span></div><div className="settings-options two-columns"><button className={`preference-option ${theme === "light" ? "selected" : ""}`} onClick={() => setTheme("light")}><span><strong><Sun size={15} />{t("light")}</strong></span>{theme === "light" && <Check size={16} />}</button><button className={`preference-option ${theme === "dark" ? "selected" : ""}`} onClick={() => setTheme("dark")}><span><strong><Moon size={15} />{t("dark")}</strong></span>{theme === "dark" && <Check size={16} />}</button></div></div></section></div>}

      {stage === "dashboard" && engineState === "offline" && <section className="engine-error-card"><CircleAlert size={30} /><div><p className="eyebrow">{t("engineUnavailableEyebrow")}</p><h2>{t("engineUnavailableTitle")}</h2><p>{t("engineUnavailableDescription")}</p>{diagnostics && <dl className="diagnostic-list"><div><dt>{t("catalog")}</dt><dd>{diagnostics.catalogCount} {t("tools")} · {t("audio")} {diagnostics.audioAvailable ? t("available") : t("unavailable")}</dd></div><div><dt>{t("bridge")}</dt><dd>{diagnostics.bridgeReady ? t("responded") : t("notConfirmed")}</dd></div><div><dt>{t("python")}</dt><dd title={diagnostics.pythonExecutable}>{diagnostics.pythonExecutable}</dd></div></dl>}</div><button className="primary-button" onClick={() => void loadTools()} disabled={loading}><RotateCcw size={17} />{t("retry")}</button></section>}

      {stage === "dashboard" && engineState === "online" && mode === "directed" && !selectedTool && <section className="workspace-card directed-tools-card"><div className="section-heading"><div><p className="eyebrow">{t("stepOne")}</p><h2>{t("chooseTool")}</h2></div><span className="tool-count">{toolCountLabel(tools.length)}</span></div><div className="guided-tools-scroll"><div className="tool-tabs" role="tablist" aria-label={t("fileTypes")}>{categories.map((category) => <button className={`tool-tab ${activeDirectedCategory === category ? "active" : ""}`} id={`tool-tab-${category}`} key={category} role="tab" aria-selected={activeDirectedCategory === category} aria-controls={`tool-panel-${activeDirectedCategory}`} onClick={() => setDirectedCategory(category)}>{categoryLabel(category)}</button>)}</div><div className="tab-panel" id={`tool-panel-${activeDirectedCategory}`} role="tabpanel" aria-labelledby={`tool-tab-${activeDirectedCategory}`}>{displayedTools.filter((tool) => tool.category === activeDirectedCategory).map((tool) => { const copy = toolCopy(tool); return <button className="tool-row" key={tool.operation_id} onClick={() => chooseTool(tool)}><span className="tool-symbol"><Layers3 size={18} /></span><span><strong>{copy.label}</strong><small>{copy.description}</small></span><ArrowRight size={17} /></button>; })}</div></div></section>}
      {stage === "dashboard" && engineState === "online" && (mode === "automatic" || selectedTool) && <section className={`drop-card ${dragging ? "drag-active" : ""}`}><div className="drop-icon"><FolderOpen size={27} /></div><h2>{selectedTool ? `${t("filesFor")} ${toolCopy(selectedTool).label}` : t("dragFiles")}</h2><p>{selectedTool ? `${selectedTool.extensions.join(", ")} · ${selectedTool.min_files}${selectedTool.max_files ? `–${selectedTool.max_files}` : "+"} ${selectedTool.min_files === 1 && selectedTool.max_files === 1 ? t("fileSingular") : t("filePlural")}` : t("selectFilesHint")}</p><button className="primary-button" onClick={() => void pickFiles()} disabled={loading || engineState !== "online"}><FileInput size={18} />{t("selectFiles")}</button><div className="drop-hint"><Settings2 size={15} /> {t("dropHint")}</div></section>}

      {stage === "tools" && <section className="workspace-card"><div className="section-heading"><div><p className="eyebrow">{t("stepTwo")}</p><h2>{t("compatibleTools")}</h2></div><span className="tool-count">{toolCountLabel(compatibleTools.length)}</span></div><div className="file-strip">{selectedFiles.map((path) => <span key={path}><FileText size={14} />{fileName(path)}</span>)}</div>{categories.length ? <div className="tool-grid">{categories.map((category) => <div className="category-group" key={category}><p className="category-label">{categoryLabel(category)}</p>{compatibleTools.filter((tool) => tool.category === category).map((tool) => { const copy = toolCopy(tool); return <button className="tool-row" key={tool.operation_id} onClick={() => chooseTool(tool)}><span className="tool-symbol"><Layers3 size={18} /></span><span><strong>{copy.label}</strong><small>{copy.description}</small></span><ArrowRight size={17} /></button>; })}</div>)}</div> : <div className="empty-state"><CircleAlert size={22} /><p>{t("noCompatible")}</p></div>}<div className="directed-next"><button className="secondary-button" onClick={resetFlow}><ArrowLeft size={16} />{t("changeFiles")}</button><span>{t("selectToolToContinue")}</span></div></section>}

      {stage === "config" && selectedTool && <section className="workspace-card config-card"><div className="section-heading"><div><p className="eyebrow">{t("stepThree")} · {toolCopy(selectedTool).category}</p><h2>{toolCopy(selectedTool).label}</h2><p className="section-description">{toolCopy(selectedTool).description}</p></div><span className="tool-symbol large-symbol"><Settings2 size={20} /></span></div><div className="file-strip">{selectedFiles.map((path) => <span key={path}><FileText size={14} />{fileName(path)}</span>)}</div>{selectedTool.operation_id === "audio_to_text" && <section className="dependency-checker" aria-live="polite"><div className="dependency-heading"><div><p className="eyebrow">{audioCopy.eyebrow}</p><h3>{audioCopy.title}</h3><p>{audioCopy.description}</p></div>{audioDependencyState?.ok && <CircleCheck size={22} className="dependency-ready-icon" />}</div>{checkingAudioDependencies ? <div className="dependency-loading"><LoaderCircle size={16} className="spin" />{audioCopy.refresh}…</div> : <div className="dependency-list">{(audioDependencyState?.dependencies || [{ id: "whisper", installed: false, details: "", installable: true }, { id: "ffmpeg", installed: false, details: "", installable: true }]).map((dependency) => <div className={`dependency-row ${dependency.installed ? "installed" : "missing"}`} key={dependency.id}><span className="dependency-status">{dependency.installed ? <Check size={15} /> : <CircleAlert size={15} />}</span><span><strong>{dependency.id === "whisper" ? "Whisper" : "FFmpeg"}</strong><small>{dependency.installed ? audioCopy.installed : audioCopy.missing}</small></span></div>)}</div>}{audioDependencyState?.ok ? <p className="dependency-ready"><CircleCheck size={15} />{audioCopy.ready}</p> : <div className="dependency-actions">{audioDependencyState?.installable !== false ? <button className="primary-button" onClick={() => void installAudio()} disabled={installingAudioDependencies || checkingAudioDependencies}>{installingAudioDependencies ? <><LoaderCircle size={16} className="spin" />{audioCopy.installing}</> : <><Wrench size={16} />{audioCopy.install}</>}</button> : <p className="dependency-unavailable">{audioCopy.unavailable}</p>}<button className="secondary-button" onClick={() => void refreshAudioDependencies()} disabled={installingAudioDependencies || checkingAudioDependencies}><RotateCcw size={15} />{audioCopy.refresh}</button></div>}</section>}{selectedTool.operation_id !== "audio_to_text" && (toolCopy(selectedTool).dependency || selectedTool.dependency_hint) && <p className="inline-hint"><CircleAlert size={15} /> {toolCopy(selectedTool).dependency || selectedTool.dependency_hint}</p>}<div className="config-form">{selectedTool.parameters.length ? selectedTool.parameters.map((name) => <label key={name}><span>{getParameterLabel(name, language)}</span>{renderParameter(name)}</label>) : <div className="no-params"><Check size={18} /> {t("noConfig")}</div>}</div><div className="directed-next"><button className="secondary-button" onClick={() => setStage(mode === "automatic" ? "tools" : "dashboard")}><ArrowLeft size={16} />{t("back")}</button><button className="primary-button" onClick={() => void runOperation()} disabled={running || engineState !== "online" || !audioReady}><Play size={17} />{t("execute")}</button></div></section>}

      {stage === "processing" && <section className="workspace-card processing-card"><div className="processing-icon"><LoaderCircle size={28} className="spin" /></div><p className="eyebrow accent">{t("processing")}</p><h2>{selectedTool ? toolCopy(selectedTool).label : t("processing")}</h2><p className="hero-copy">{t("engineWorking")}</p><button className="secondary-button console-toggle" onClick={() => setConsoleVisible((visible) => !visible)}><Terminal size={15} />{consoleVisible ? t("hideConsole") : t("showConsole")}</button>{consoleVisible && <pre className="process-console" aria-live="polite">{consoleLines.length ? consoleLines.join("\n") : t("waitingProcess")}</pre>}<div className="progress-track"><span style={{ width: `${progress}%` }} /></div><div className="progress-meta"><span>{progress}% {t("completedPercent")}</span><button className="secondary-button danger-button" onClick={() => void cancelRunningOperation()} disabled={!running}><Square size={14} />{t("cancel")}</button></div></section>}

      {stage === "results" && <section className="workspace-card results-card"><div className="processing-icon success-icon"><CircleCheck size={28} /></div><p className="eyebrow accent">{t("processCompleted")}</p><h2>{t("filesReady")}</h2><p className="hero-copy">{outputs.length} {t("resultsGenerated")} {selectedTool ? toolCopy(selectedTool).label : ""}.</p><div className="output-list">{outputs.map((path) => <button key={path} className="output-row" onClick={() => void openOutput(path)}><FileText size={18} /><span>{fileName(path)}<small>{path}</small></span><FolderOpen size={16} /></button>)}</div><div className="directed-next"><button className="secondary-button" onClick={resetFlow}><RotateCcw size={16} />{t("processMore")}</button>{outputs[0] && <button className="primary-button" onClick={() => void openOutput(outputs[0].replace(/[\\/][^\\/]+$/, ""))}><FolderOpen size={17} />{t("openFolder")}</button>}</div></section>}

      </div>
      <footer className="footer-note"><LoaderCircle size={14} /> {engineState === "online" ? t("connectedFlow") : t("offlineFlow")}</footer>
    </main>
  );
}

export default App;
