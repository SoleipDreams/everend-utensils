import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent, PointerEvent as ReactPointerEvent } from "react";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open } from "@tauri-apps/plugin-dialog";
import McpSettingsPanel from "./McpSettingsPanel";
import StartupSettingsPanel from "./StartupSettingsPanel";
import { listLocalPdfDrafts, type LocalPdfDraft } from "./editor/drafts";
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
  Maximize2,
  PenLine,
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
import { audioDependencies, cancelOperation, createRequestId, engineDiagnostics, installAudioDependencies, installVideoDependencies, openExternal, openFile, openPath, requestBridge, startOperation, videoDependencies } from "./bridge";
import type { AudioDependency, BridgeEvent, EngineDiagnostics, ImageFormat, OutputSettings, Tool } from "./types";
import { getParameterLabel, getToolCopy, getTranslation, isLanguage, languageOptions, localizeError, type Language } from "./i18n";

type Mode = "automatic" | "directed";
type Stage = "dashboard" | "tools" | "config" | "processing" | "results" | "editor";
type EngineState = "connecting" | "online" | "offline";
type VisualStyle = "serene" | "contrast" | "mono";
type SettingsTab = "general" | "mcp";
type Theme = "light" | "dark";
type EditorWindowMode = "dynamic" | "maximized" | "unchanged";
type CropRect = { x: number; y: number; width: number; height: number };
type ImagePreview = { data_uri: string; width: number; height: number };
const isTauriRuntime = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
const INTRO_MIN_DURATION = 2400;
const repositoryUrl = "https://github.com/SoleipDreams/everend-utensils";
const donationUrl = "https://ko-fi.com/heinzdbv";
const PDFEditor = lazy(() => import("./editor/PDFEditor"));

const plannedEditors: Tool[] = [
  { operation_id: "raw_photo_editor", label: "Photo RAW editor", category: "Imágenes", description: "Revela fotos RAW de forma no destructiva.", extensions: [".dng", ".nef", ".cr2", ".cr3", ".arw", ".orf", ".rw2", ".raf", ".srw", ".pef", ".3fr", ".iiq"], min_files: 1, max_files: 1, parameters: [], dependency_hint: null, execution_mode: "editor", availability: "planned" },
  { operation_id: "video_cropper", label: "Video Cropper", category: "Video", description: "Recorta un video a un encuadre seleccionado.", extensions: [".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"], min_files: 1, max_files: 1, parameters: [], dependency_hint: null, execution_mode: "editor", availability: "planned" },
  { operation_id: "audio_cropper", label: "Audio Cropper", category: "Audio", description: "Recorta un audio al fragmento que necesitas.", extensions: [".mp3", ".wav", ".opus", ".ogg", ".m4a", ".aac", ".flac", ".wma"], min_files: 1, max_files: 1, parameters: [], dependency_hint: null, execution_mode: "editor", availability: "planned" },
];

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

function parentDirectory(path: string): string {
  const separator = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  if (separator < 0) return path;
  if (separator === 0) return path.slice(0, 1);
  if (separator === 2 && path[1] === ":") return path.slice(0, 3);
  return path.slice(0, separator);
}

function defaultParameters(tool: Tool, imageFormats: ImageFormat[], language: Language): Record<string, unknown> {
  switch (tool.operation_id) {
    case "youtube_download": return { url: "", quality: "1080", format: "mp4" };
    case "split_pdf": return { pages_per_file: 1 };
    case "add_watermark": return { watermark_text: "" };
    case "resize_image": return { width: 800, height: 600 };
    case "enhance_image": return { scale: 4, tile_size: 256 };
    case "compress_image": return { quality: 85 };
    case "crop_image": return { x: 0, y: 0, width: 400, height: 300 };
    case "convert_format": return { format: imageFormats[0]?.format || "PNG", extension: imageFormats[0]?.extension || ".png" };
    case "convert_video": return { container: "mp4", profile: "compatible" };
    case "audio_to_text": return { language, model: "base" };
    default: return {};
  }
}

function compatible(tool: Tool, paths: string[]): boolean {
  if (paths.length < tool.min_files) return false;
  if (tool.max_files !== null && paths.length > tool.max_files) return false;
  return paths.every((path) => tool.extensions.includes(`.${path.split(".").pop()?.toLowerCase()}`));
}

function clampCropRect(rect: CropRect, imageWidth: number, imageHeight: number): CropRect {
  const minimum = Math.min(10, imageWidth, imageHeight);
  const width = Math.min(imageWidth, Math.max(minimum, rect.width));
  const height = Math.min(imageHeight, Math.max(minimum, rect.height));
  return {
    x: Math.max(0, Math.min(imageWidth - width, rect.x)),
    y: Math.max(0, Math.min(imageHeight - height, rect.y)),
    width,
    height,
  };
}

type CropInteraction = {
  kind: "create" | "move" | "resize";
  start: { x: number; y: number };
  origin: CropRect;
};

function CropPreview({
  preview,
  crop,
  language,
  onCropChange,
}: {
  preview: ImagePreview;
  crop: CropRect;
  language: Language;
  onCropChange: (next: CropRect) => void;
}) {
  const viewportRef = useRef<HTMLDivElement>(null);
  const interactionRef = useRef<CropInteraction | null>(null);
  const cropRef = useRef(crop);
  const [interacting, setInteracting] = useState(false);

  useEffect(() => {
    cropRef.current = crop;
  }, [crop]);

  const pointFromEvent = useCallback((event: PointerEvent) => {
    const viewport = viewportRef.current;
    if (!viewport) return { x: 0, y: 0 };
    const bounds = viewport.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(preview.width, ((event.clientX - bounds.left) / bounds.width) * preview.width)),
      y: Math.max(0, Math.min(preview.height, ((event.clientY - bounds.top) / bounds.height) * preview.height)),
    };
  }, [preview.height, preview.width]);

  useEffect(() => {
    if (!interacting) return undefined;

    const handleMove = (event: PointerEvent) => {
      const interaction = interactionRef.current;
      if (!interaction) return;
      const point = pointFromEvent(event);
      const deltaX = point.x - interaction.start.x;
      const deltaY = point.y - interaction.start.y;
      let next: CropRect;

      if (interaction.kind === "create") {
        next = clampCropRect({
          x: Math.min(interaction.start.x, point.x),
          y: Math.min(interaction.start.y, point.y),
          width: Math.abs(deltaX),
          height: Math.abs(deltaY),
        }, preview.width, preview.height);
      } else if (interaction.kind === "resize") {
        next = clampCropRect({
          ...interaction.origin,
          width: point.x - interaction.origin.x,
          height: point.y - interaction.origin.y,
        }, preview.width, preview.height);
      } else {
        next = clampCropRect({
          ...interaction.origin,
          x: interaction.origin.x + deltaX,
          y: interaction.origin.y + deltaY,
        }, preview.width, preview.height);
      }
      onCropChange(next);
    };

    const handleUp = () => {
      interactionRef.current = null;
      setInteracting(false);
    };

    window.addEventListener("pointermove", handleMove);
    window.addEventListener("pointerup", handleUp);
    return () => {
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleUp);
    };
  }, [interacting, onCropChange, pointFromEvent, preview.height, preview.width]);

  const startInteraction = (kind: CropInteraction["kind"], event: ReactPointerEvent<HTMLElement>, origin: CropRect) => {
    event.preventDefault();
    event.stopPropagation();
    interactionRef.current = { kind, start: pointFromEvent(event.nativeEvent), origin };
    setInteracting(true);
  };

  const startNewSelection = (event: ReactPointerEvent<HTMLElement>) => {
    const point = pointFromEvent(event.nativeEvent);
    startInteraction("create", event, { x: point.x, y: point.y, width: 0, height: 0 });
  };

  const left = (crop.x / preview.width) * 100;
  const top = (crop.y / preview.height) * 100;
  const width = (crop.width / preview.width) * 100;
  const height = (crop.height / preview.height) * 100;
  const copy = language === "es"
    ? { image: "Previsualización de la imagen", selection: "Área de recorte seleccionada", handle: "Cambiar tamaño del recorte" }
    : { image: "Image preview", selection: "Selected crop area", handle: "Resize crop" };

  return (
    <div
      ref={viewportRef}
      className="crop-preview-viewport"
      style={{ aspectRatio: `${preview.width} / ${preview.height}` }}
      onPointerDown={startNewSelection}
      role="application"
      aria-label={copy.image}
    >
      <img src={preview.data_uri} alt={copy.image} draggable={false} />
      <div
        className={`crop-selection${interacting ? " is-interacting" : ""}`}
        style={{ left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%` }}
        onPointerDown={(event) => startInteraction("move", event, cropRef.current)}
        role="img"
        aria-label={copy.selection}
      >
        <span className="crop-grid" aria-hidden="true" />
        <span
          className="crop-handle crop-handle-se"
          onPointerDown={(event) => startInteraction("resize", event, cropRef.current)}
          aria-label={copy.handle}
        />
      </div>
    </div>
  );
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
  const [editorWindowMode, setEditorWindowMode] = useState<EditorWindowMode>(() => {
    const stored = window.localStorage.getItem("everend-editor-window-mode");
    return stored === "maximized" || stored === "unchanged" ? stored : "dynamic";
  });
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("general");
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
  const [recentToolIds, setRecentToolIds] = useState<string[]>(() => {
    try {
      const stored = JSON.parse(window.localStorage.getItem("everend-recent-tools") || "[]");
      return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === "string").slice(0, 6) : [];
    } catch { return []; }
  });
  const [savedPdfDrafts, setSavedPdfDrafts] = useState<LocalPdfDraft[]>([]);
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [parameters, setParameters] = useState<Record<string, unknown>>({});
  const [cropPreview, setCropPreview] = useState<ImagePreview | null>(null);
  const [cropPreviewLoading, setCropPreviewLoading] = useState(false);
  const [cropPreviewError, setCropPreviewError] = useState<string | null>(null);
  const [outputs, setOutputs] = useState<string[]>([]);
  const [progress, setProgress] = useState(0);
  const [consoleLines, setConsoleLines] = useState<string[]>([]);
  const [consoleVisible, setConsoleVisible] = useState(false);
  const [loading, setLoading] = useState(true);
  const [introVisible, setIntroVisible] = useState(true);
  const [introLeaving, setIntroLeaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [cancelRequested, setCancelRequested] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [engineState, setEngineState] = useState<EngineState>("connecting");
  const [diagnostics, setDiagnostics] = useState<EngineDiagnostics | null>(null);
  const [audioDependencyState, setAudioDependencyState] = useState<{ ok: boolean; dependencies: AudioDependency[]; installable: boolean } | null>(null);
  const [checkingAudioDependencies, setCheckingAudioDependencies] = useState(false);
  const [installingAudioDependencies, setInstallingAudioDependencies] = useState(false);
  const [videoDependencyState, setVideoDependencyState] = useState<{ ok: boolean; dependencies: AudioDependency[]; installable: boolean } | null>(null);
  const [checkingVideoDependencies, setCheckingVideoDependencies] = useState(false);
  const [installingVideoDependencies, setInstallingVideoDependencies] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const activeRequestId = useRef<string | null>(null);
  const introStartedAt = useRef(performance.now());
  const introDismissed = useRef(false);
  const languageRef = useRef(language);
  const editorWindowSnapshot = useRef<{ wasMaximized: boolean; restoreOnExit: boolean } | null>(null);
  const editorWindowActive = useRef(false);
  const t = (key: Parameters<typeof getTranslation>[1]) => getTranslation(language, key);
  const toolCopy = (tool: Tool) => getToolCopy(tool, language);

  function rememberRecentTool(tool: Tool) {
    const next = [tool.operation_id, ...recentToolIds.filter((id) => id !== tool.operation_id)].slice(0, 6);
    setRecentToolIds(next);
    try { window.localStorage.setItem("everend-recent-tools", JSON.stringify(next)); } catch { /* Recent tools are optional when storage is unavailable. */ }
  }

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
    window.localStorage.setItem("everend-editor-window-mode", editorWindowMode);
  }, [editorWindowMode, language, theme, visualStyle]);

  useEffect(() => {
    const inputFile = selectedFiles[0];
    const isCropConfiguration = stage === "config" && selectedTool?.operation_id === "crop_image" && Boolean(inputFile);
    if (!isCropConfiguration) {
      setCropPreview(null);
      setCropPreviewLoading(false);
      setCropPreviewError(null);
      return undefined;
    }

    let active = true;
    setCropPreview(null);
    setCropPreviewError(null);
    setCropPreviewLoading(true);
    void requestBridge("preview_image", { input_file: inputFile })
      .then((response) => {
        if (!active) return;
        const candidate = response.preview as Partial<ImagePreview> | undefined;
        if (!response.ok || !candidate || typeof candidate.data_uri !== "string" || typeof candidate.width !== "number" || typeof candidate.height !== "number") {
          throw new Error(String(response.reason || "No se pudo cargar la previsualización."));
        }
        const nextPreview = candidate as ImagePreview;
        setCropPreview(nextPreview);
        setParameters((current) => {
          const currentWidth = Number(current.width) || 400;
          const currentHeight = Number(current.height) || 300;
          const crop = clampCropRect({
            x: Number(current.x) || 0,
            y: Number(current.y) || 0,
            width: currentWidth,
            height: currentHeight,
          }, nextPreview.width, nextPreview.height);
          return { ...current, ...crop };
        });
      })
      .catch((previewError) => {
        if (active) setCropPreviewError(previewError instanceof Error ? previewError.message : "No se pudo cargar la previsualización.");
      })
      .finally(() => {
        if (active) setCropPreviewLoading(false);
      });

    return () => {
      active = false;
    };
  }, [selectedFiles, selectedTool?.operation_id, stage]);

  const enterEditorWindow = useCallback(async () => {
    if (!isTauriRuntime || editorWindowMode === "unchanged" || editorWindowActive.current) return;
    const appWindow = getCurrentWindow();
    editorWindowActive.current = true;
    try {
      editorWindowSnapshot.current = {
        wasMaximized: await appWindow.isMaximized(),
        restoreOnExit: editorWindowMode === "dynamic",
      };
      await appWindow.maximize();
    } catch (windowError) {
      editorWindowActive.current = false;
      editorWindowSnapshot.current = null;
      console.warn("Could not maximize the editor window.", windowError);
    }
  }, [editorWindowMode]);

  const leaveEditorWindow = useCallback(async () => {
    if (!isTauriRuntime || !editorWindowActive.current) return;
    const snapshot = editorWindowSnapshot.current;
    editorWindowActive.current = false;
    editorWindowSnapshot.current = null;
    if (!snapshot?.restoreOnExit || snapshot.wasMaximized) return;
    try {
      await getCurrentWindow().unmaximize();
    } catch (windowError) {
      console.warn("Could not restore the editor window.", windowError);
    }
  }, [editorWindowMode]);

  useEffect(() => {
    if (stage === "editor") void enterEditorWindow();
    else void leaveEditorWindow();
  }, [enterEditorWindow, leaveEditorWindow, stage]);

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
      const [response, formatsResponse, outputSettingsResponse, audioResponse, videoResponse] = await Promise.all([
        requestBridge("list_tools"),
        requestBridge("list_image_formats"),
        requestBridge("get_output_settings"),
        audioDependencies(),
        videoDependencies(),
      ]);
      if (!response.ok || !response.tools?.length) {
        throw new Error(String(response.reason || getTranslation(languageRef.current, "errorBridgeCatalog")));
      }
      const audioAvailable = response.tools.some((tool) => tool.operation_id === "audio_to_text");
      const videoConverterAvailable = response.tools.some((tool) => tool.operation_id === "convert_video");
      if (!videoConverterAvailable) {
        throw new Error(languageRef.current === "es"
          ? "El motor de Python no incluye el conversor de video. Sal de Everend Utensils desde el icono de la bandeja y vuelve a abrirlo."
          : "The Python engine does not include video conversion. Exit Everend Utensils from the tray icon, then reopen it.");
      }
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
      if (!videoResponse.dependencies) {
        throw new Error(languageRef.current === "es"
          ? "El puente de Python no reconoce la comprobación de FFmpeg. Sal de Everend Utensils desde el icono de la bandeja y vuelve a abrirlo."
          : "The Python bridge does not recognize the FFmpeg check. Exit Everend Utensils from the tray icon, then reopen it.");
      }
      setTools(response.tools);
      setImageFormats(formatsResponse.formats);
      setOutputSettings(outputSettingsResponse.output_settings);
      setAudioDependencyState({ ok: Boolean(audioResponse.ok), dependencies: audioResponse.dependencies, installable: audioResponse.installable !== false });
      setVideoDependencyState({ ok: Boolean(videoResponse.ok), dependencies: videoResponse.dependencies as AudioDependency[], installable: videoResponse.installable !== false });
      setEngineState("online");
    } catch (reason) {
      setTools([]);
      setImageFormats([]);
      setOutputSettings(null);
      setEngineState("offline");
      const diagnosis = await engineDiagnostics().catch(() => null);
      setDiagnostics(diagnosis);
      const failure = reason instanceof Error ? reason.message : String(reason);
      const detail = diagnosis?.bridgeReady ? failure : diagnosis?.message || failure;
      setError(diagnosis?.bridgeReady
        ? localizeError(detail, languageRef.current)
        : getTranslation(languageRef.current, "errorConnect") + " " + localizeError(detail, languageRef.current));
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

  async function refreshVideoDependencies() {
    setCheckingVideoDependencies(true);
    try {
      const response = await videoDependencies();
      if (!response.dependencies) throw new Error(String(response.reason || "No se pudo comprobar la instalación de video."));
      setVideoDependencyState({ ok: Boolean(response.ok), dependencies: response.dependencies as AudioDependency[], installable: response.installable !== false });
    } catch (checkError) {
      setError(localizeError(checkError instanceof Error ? checkError.message : "No se pudo comprobar la instalación de video.", language));
    } finally {
      setCheckingVideoDependencies(false);
    }
  }

  async function installVideo() {
    setInstallingVideoDependencies(true);
    setError(null);
    try {
      const response = await installVideoDependencies();
      if (!response.ok || !response.dependencies) throw new Error(String(response.reason || "No se pudo instalar FFmpeg."));
      setVideoDependencyState({ ok: true, dependencies: response.dependencies as AudioDependency[], installable: response.installable !== false });
    } catch (installError) {
      setError(localizeError(installError instanceof Error ? installError.message : "No se pudo instalar FFmpeg.", language));
      await refreshVideoDependencies();
    } finally {
      setInstallingVideoDependencies(false);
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
    if (selectedTool) {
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
      if (payload.type === "error") { setRunning(false); setCancelRequested(false); setStage("config"); setError(localizeError(payload.reason || getTranslation(languageRef.current, "errorOperation"), languageRef.current)); }
      if (payload.type === "result" && payload.ok) { setRunning(false); setCancelRequested(false); setProgress(100); setOutputs(payload.output_files || []); setStage("results"); }
    }).then((cleanup) => { if (active) unlisten = cleanup; else cleanup(); });
    return () => { active = false; unlisten?.(); };
  }, []);

  const displayedTools = mode === "directed" && stage === "dashboard" && !selectedTool ? tools : compatibleTools;
  const categories = useMemo(() => Array.from(new Set(displayedTools.map((tool) => tool.category))), [displayedTools]);
  const guidedCatalog = useMemo(() => [...displayedTools, ...plannedEditors], [displayedTools]);
  const guidedCategories = useMemo(() => Array.from(new Set(guidedCatalog.map((tool) => tool.category))), [guidedCatalog]);
  const youtubeTool = useMemo(() => tools.find((tool) => tool.operation_id === "youtube_download"), [tools]);
  const recentTools = recentToolIds
    .map((id) => tools.find((tool) => tool.operation_id === id))
    .filter((tool): tool is Tool => Boolean(tool && tool.availability !== "planned"));
  const activeDirectedCategory = guidedCategories.includes(directedCategory) ? directedCategory : (guidedCategories[0] || "");
  const expandsDropZone = stage === "dashboard" && engineState === "online" && (mode === "automatic" || Boolean(selectedTool));
  const categoryLabel = (category: string) => {
    const sourceTool = guidedCatalog.find((tool) => tool.category === category) || tools.find((tool) => tool.category === category);
    return sourceTool ? getToolCopy(sourceTool, language).category : category;
  };
  const toolCountLabel = (count: number) => `${count} ${t("available")}`;

  function chooseMode(nextMode: Mode) {
    setMode(nextMode); setStage("dashboard"); setSelectedTool(null); setSelectedFiles([]); setCompatibleTools([]); setDirectedCategory(""); setYoutubeUrl(""); setError(null);
  }

  function startYoutubeFromAutomatic() {
    const url = youtubeUrl.trim();
    if (!youtubeTool) return;
    if (!url) {
      setError(language === "es" ? "Pega una URL de video antes de continuar." : "Paste a video URL before continuing.");
      return;
    }
    setSelectedTool(youtubeTool);
    setSelectedFiles([]);
    setCompatibleTools([]);
    setParameters({ ...defaultParameters(youtubeTool, imageFormats, language), url });
    setError(null);
    setStage("config");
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
    const selected = await open({ multiple: selectedTool?.max_files !== 1, directory: false, title: t("chooseFilesDialog") });
    const paths = selected ? (Array.isArray(selected) ? selected : [selected]) : [];
    await handleFiles(paths);
  }

  function chooseTool(tool: Tool) {
    if (tool.availability === "planned") { setError(t("editorComingSoon")); return; }
    rememberRecentTool(tool);
    if (tool.execution_mode === "editor") {
      setSelectedTool(tool);
      setError(null);
      setSavedPdfDrafts(tool.operation_id === "pdf_editor" ? listLocalPdfDrafts() : []);
      if (!(mode === "automatic" && selectedFiles.length)) setSelectedFiles([]);
      setStage("dashboard");
    }
    else if (mode === "automatic") void acceptForTool(tool, selectedFiles);
    else if (tool.operation_id === "youtube_download") {
      setSelectedTool(tool);
      setSelectedFiles([]);
      setParameters(defaultParameters(tool, imageFormats, language));
      setError(null);
      setStage("config");
    } else { setSelectedTool(tool); setError(null); }
  }

  function chooseRecentTool(tool: Tool) {
    if (tool.availability === "planned") return;
    rememberRecentTool(tool);
    setError(null);
    setSelectedTool(tool);
    setSelectedFiles([]);
    if (tool.operation_id === "pdf_editor") setSavedPdfDrafts(listLocalPdfDrafts());
    else setSavedPdfDrafts([]);
    if (tool.operation_id === "youtube_download") {
      setParameters(defaultParameters(tool, imageFormats, language));
      setStage("config");
    } else {
      setParameters(defaultParameters(tool, imageFormats, language));
      setStage("dashboard");
    }
  }

  const renderGuidedToolRows = (toolsToRender: Tool[]) => toolsToRender.map((tool) => {
    const copy = toolCopy(tool);
    const isEditor = tool.execution_mode === "editor";
    return <button className={`tool-row ${isEditor ? "editor-tool-row" : ""}`} key={tool.operation_id} onClick={() => chooseTool(tool)}><span className="tool-symbol">{isEditor ? <PenLine size={18} /> : <Layers3 size={18} />}</span><span><strong>{copy.label}</strong><small>{copy.description}</small></span><ArrowRight size={17} /></button>;
  });

  function updateParameter(name: string, value: unknown) { setParameters((current) => ({ ...current, [name]: value })); }

  async function runOperation() {
    if (!selectedTool || engineState !== "online") return;
    if (selectedTool.operation_id === "audio_to_text" && !audioDependencyState?.ok) {
      setError(language === "es" ? "Instala Whisper y FFmpeg antes de continuar." : "Install Whisper and FFmpeg before continuing.");
      return;
    }
    if (selectedTool.operation_id === "convert_video" && !videoDependencyState?.ok) {
      setError(language === "es" ? "Instala FFmpeg antes de convertir videos." : "Install FFmpeg before converting videos.");
      return;
    }
    if (selectedTool.operation_id === "add_watermark" && !String(parameters.watermark_text || "").trim()) { setError(t("errorWatermark")); return; }
    if (selectedTool.operation_id === "youtube_download" && !String(parameters.url || "").trim()) {
      setError(language === "es" ? "Introduce una URL de video antes de continuar." : "Enter a video URL before continuing.");
      return;
    }
    const requestId = createRequestId("run_operation");
    activeRequestId.current = requestId; setError(null); setProgress(0); setConsoleLines([]); setConsoleVisible(true); setCancelRequested(false); setRunning(true); setStage("processing");
    try {
      const accepted = await startOperation(requestId, selectedTool, selectedFiles, parameters);
      if (!accepted.ok) throw new Error(String(accepted.reason || t("errorStart")));
    } catch (operationError) {
      setRunning(false); setCancelRequested(false); setStage("config"); setError(localizeError(operationError instanceof Error ? operationError.message : t("errorStart"), language));
    }
  }

  async function cancelRunningOperation() {
    if (!activeRequestId.current) return;
    try {
      await cancelOperation(activeRequestId.current);
      setCancelRequested(true);
      setConsoleLines((current) => [...current, language === "es" ? "Cancelación solicitada; se detendrá en el próximo punto seguro…" : "Cancellation requested; stopping at the next safe point…"]);
    }
    catch (cancelError) { setCancelRequested(false); setError(localizeError(cancelError instanceof Error ? cancelError.message : t("errorCancel"), language)); }
  }

  function resetFlow() {
    setStage("dashboard"); setSelectedFiles([]); setSelectedTool(null); setCompatibleTools([]); setOutputs([]); setParameters({}); setYoutubeUrl(""); setProgress(0); setConsoleLines([]); setConsoleVisible(false); setCancelRequested(false); setError(null);
  }

  async function openOutput(path: string) {
    try { await openFile(path); } catch (openError) { setError(localizeError(openError instanceof Error ? openError.message : t("errorOpen"), language)); }
  }

  async function openOutputFolder(path: string) {
    try { await openPath(parentDirectory(path)); } catch (openError) { setError(localizeError(openError instanceof Error ? openError.message : t("errorOpen"), language)); }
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
    if (name === "url") return <input aria-label={getParameterLabel(name, language)} type="url" value={String(value)} placeholder="https://…" onChange={(event) => updateParameter(name, event.target.value)} />;
    if (name === "quality" && selectedTool?.operation_id === "youtube_download") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => updateParameter(name, event.target.value)}><option value="best">{language === "es" ? "Mejor disponible" : "Best available"}</option><option value="2160">2160p (4K)</option><option value="1440">1440p</option><option value="1080">1080p</option><option value="720">720p</option><option value="480">480p</option><option value="360">360p</option></select>;
    if (name === "format" && selectedTool?.operation_id === "youtube_download") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => updateParameter(name, event.target.value)}><option value="mp4">MP4</option><option value="webm">WebM</option></select>;
    if (name === "container" && selectedTool?.operation_id === "convert_video") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => { const container = event.target.value; updateParameter(name, container); if (container !== "mov" && parameters.profile === "editing") updateParameter("profile", "compatible"); }}>{[["mp4", "MP4"], ["mov", "MOV"], ["mkv", "MKV"], ["webm", "WebM"], ["avi", "AVI"]].map(([container, label]) => <option value={container} key={container}>{label}</option>)}</select>;
    if (name === "profile" && selectedTool?.operation_id === "convert_video") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => { const profile = event.target.value; updateParameter(name, profile); if (profile === "editing") updateParameter("container", "mov"); }}>{[["compatible", language === "es" ? "Compatible · estándar" : "Compatible · standard"], ["editing", language === "es" ? "Edición · ProRes 422 (MOV)" : "Editing · ProRes 422 (MOV)"]].map(([profile, label]) => <option value={profile} key={profile}>{label}</option>)}</select>;
    if (name === "watermark_text") return <input aria-label={getParameterLabel(name, language)} value={String(value)} placeholder={t("exampleWatermark")} onChange={(event) => updateParameter(name, event.target.value)} />;
    if (name === "language") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => updateParameter(name, event.target.value)}>{languageOptions.map((option) => <option value={option.value} key={option.value}>{option.nativeLabel}</option>)}</select>;
    if (name === "format") return <select value={String(value)} onChange={(event) => { const selected = imageFormats.find((format) => format.format === event.target.value); updateParameter("format", event.target.value); updateParameter("extension", selected?.extension || ".png"); }}>{imageFormats.map((format) => <option value={format.format} key={format.format}>{format.label}</option>)}</select>;
    if (name === "scale") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => updateParameter(name, Number(event.target.value))}><option value="2">2×</option><option value="3">3×</option><option value="4">4×</option></select>;
    if (name === "tile_size") return <select aria-label={getParameterLabel(name, language)} value={String(value)} onChange={(event) => updateParameter(name, Number(event.target.value))}><option value="0">{language === "es" ? "Automático" : "Automatic"}</option><option value="128">128 px</option><option value="256">256 px</option><option value="512">512 px</option></select>;
    const min = name === "quality" ? 1 : name === "pages_per_file" ? 1 : 0;
    const max = name === "quality" ? 100 : 10000;
    return <input aria-label={getParameterLabel(name, language)} type="number" min={min} max={max} value={Number(value)} onChange={(event) => updateParameter(name, Number(event.target.value))} />;
  };

  const audioCopy = language === "es"
    ? { eyebrow: "COMPROBADOR DE AUDIO", title: "Dependencias listas para transcribir", description: "Comprueba el entorno y habilita la transcripción cuando todo esté preparado.", installed: "Instalado", missing: "Falta instalar", install: "Instalar dependencias", installing: "Instalando…", refresh: "Comprobar de nuevo", ready: "Whisper y FFmpeg ya están instalados.", unavailable: "Este entorno no permite instalar dependencias automáticamente." }
    : { eyebrow: "AUDIO CHECK", title: "Dependencies ready for transcription", description: "Check the environment and enable transcription when everything is ready.", installed: "Installed", missing: "Not installed", install: "Install dependencies", installing: "Installing…", refresh: "Check again", ready: "Whisper and FFmpeg are already installed.", unavailable: "This environment cannot install dependencies automatically." };

  const audioReady = selectedTool?.operation_id !== "audio_to_text" || audioDependencyState?.ok === true;
  const videoCopy = language === "es"
    ? { eyebrow: "COMPROBADOR DE VIDEO", title: "FFmpeg para convertir videos", description: "La conversión se ejecuta localmente. Puedes instalar FFmpeg desde aquí si hace falta.", installed: "Instalado", missing: "Falta instalar", install: "Instalar FFmpeg", installing: "Instalando…", refresh: "Comprobar de nuevo", ready: "FFmpeg está listo para convertir.", unavailable: "Este entorno no permite instalar FFmpeg automáticamente." }
    : { eyebrow: "VIDEO CHECK", title: "FFmpeg for video conversion", description: "Conversion runs locally. Install FFmpeg here if it is missing.", installed: "Installed", missing: "Not installed", install: "Install FFmpeg", installing: "Installing…", refresh: "Check again", ready: "FFmpeg is ready for conversion.", unavailable: "This environment cannot install FFmpeg automatically." };
  const videoReady = selectedTool?.operation_id !== "convert_video" || videoDependencyState?.ok === true;
  const videoDependencyPanel = selectedTool?.operation_id === "convert_video" && <section className="dependency-checker" aria-live="polite"><div className="dependency-heading"><div><p className="eyebrow">{videoCopy.eyebrow}</p><h3>{videoCopy.title}</h3><p>{videoCopy.description}</p></div>{videoDependencyState?.ok && <CircleCheck size={22} className="dependency-ready-icon" />}</div>{checkingVideoDependencies ? <div className="dependency-loading"><LoaderCircle size={16} className="spin" />{videoCopy.refresh}…</div> : <div className="dependency-list">{(videoDependencyState?.dependencies || [{ id: "ffmpeg" as const, installed: false, details: "", installable: true }]).map((dependency) => <div className={`dependency-row ${dependency.installed ? "installed" : "missing"}`} key={dependency.id}><span className="dependency-status">{dependency.installed ? <Check size={15} /> : <CircleAlert size={15} />}</span><span><strong>FFmpeg</strong><small>{dependency.installed ? videoCopy.installed : videoCopy.missing}</small></span></div>)}</div>}{videoDependencyState?.ok ? <p className="dependency-ready"><CircleCheck size={15} />{videoCopy.ready}</p> : <div className="dependency-actions">{videoDependencyState?.installable !== false ? <button className="primary-button" onClick={() => void installVideo()} disabled={installingVideoDependencies || checkingVideoDependencies}>{installingVideoDependencies ? <><LoaderCircle size={16} className="spin" />{videoCopy.installing}</> : <><Wrench size={16} />{videoCopy.install}</>}</button> : <p className="dependency-unavailable">{videoCopy.unavailable}</p>}<button className="secondary-button" onClick={() => void refreshVideoDependencies()} disabled={installingVideoDependencies || checkingVideoDependencies}><RotateCcw size={15} />{videoCopy.refresh}</button></div>}</section>;
  const cropCopy = language === "es"
    ? { title: "Previsualización del recorte", description: "Arrastra el marco para moverlo, tira de la esquina para cambiar su tamaño o dibuja una nueva selección sobre la imagen.", loading: "Cargando previsualización…", error: "No se pudo cargar la previsualización de esta imagen.", dimensions: "Tamaño original" }
    : { title: "Crop preview", description: "Drag the frame to move it, pull the corner to resize it, or draw a new selection over the image.", loading: "Loading preview…", error: "This image preview could not be loaded.", dimensions: "Original size" };
  const cropRect: CropRect = {
    x: Number(parameters.x) || 0,
    y: Number(parameters.y) || 0,
    width: Number(parameters.width) || 400,
    height: Number(parameters.height) || 300,
  };
  const editorWindowCopy = language === "es"
    ? { title: "Ventana del editor PDF", description: "Elige cómo debe comportarse la ventana al entrar y salir del editor.", dynamic: "Automático", dynamicDescription: "Maximiza al entrar y restaura el tamaño al salir.", maximized: "Siempre maximizada", maximizedDescription: "Abre el editor y conserva la ventana maximizada.", unchanged: "Conservar tamaño", unchangedDescription: "Abre el editor sin cambiar el tamaño actual." }
    : { title: "PDF editor window", description: "Choose how the window behaves when entering and leaving the editor.", dynamic: "Automatic", dynamicDescription: "Maximize on enter and restore the size on exit.", maximized: "Always maximized", maximizedDescription: "Open the editor and keep the window maximized.", unchanged: "Keep current size", unchangedDescription: "Open the editor without changing the current size." };

  if (stage === "editor" && selectedFiles[0]) {
    return <Suspense fallback={<main className="app-shell"><section className="workspace-card processing-card"><LoaderCircle size={28} className="spin" /><h2>{language === "es" ? "Cargando editor PDF..." : "Loading PDF editor..."}</h2></section></main>}><PDFEditor path={selectedFiles[0]} language={language} onClose={resetFlow} /></Suspense>;
  }

  return (
    <main className={`app-shell ${dragging ? "is-dragging" : ""} ${expandsDropZone ? "expanded-drop-workspace" : ""} ${mode === "directed" && stage === "dashboard" && !selectedTool ? "guided-tools-workspace" : ""}`}>
      {introVisible && <div className={`intro-screen ${introLeaving ? "is-leaving" : ""}`} role="status" aria-live="polite" aria-label={language === "es" ? "Cargando Everend Utensils" : "Loading Everend Utensils"}>
        <div className="intro-content">
          <div className="intro-orbit"><div className="intro-logo"><img src="/everend-utensils.ico" alt="" /></div></div>
          <p className="intro-brand">EVEREND UTENSILS</p>
          <p className="intro-message">{language === "es" ? "Preparando tu espacio de trabajo" : "Preparing your workspace"}</p>
          <div className="intro-progress" aria-hidden="true"><span /></div>
        </div>
      </div>}
      <header className="topbar"><button className="brand-lockup" onClick={() => { setSettingsOpen(false); setBrandMenuOpen(true); }} aria-label={brandMenuCopy[language].title} aria-haspopup="dialog" aria-expanded={brandMenuOpen}><span className="brand-mark"><img src="/everend-utensils.ico" alt="" /></span><span><span className="eyebrow">EVEREND</span><span className="brand-name">Utensils</span></span></button><div className="topbar-actions"><div className="mode-toolbar" aria-label={t("workMode")}><button className={mode === "automatic" ? "active" : ""} onClick={() => chooseMode("automatic")}><Sparkles size={17} />{t("automatic")}</button><button className={mode === "directed" ? "active" : ""} onClick={() => chooseMode("directed")}><Wrench size={17} />{t("directed")}</button></div><div className="connection-state"><span className={`status-dot ${engineState === "online" ? "online" : "offline"}`} />{engineState === "connecting" ? t("connecting") : engineState === "online" ? t("online") : t("offline")}</div><button className="settings-button" onClick={() => { setBrandMenuOpen(false); setSettingsTab("general"); setSettingsOpen(true); }} aria-label={t("settings")} aria-haspopup="dialog" aria-expanded={settingsOpen}><Settings2 size={17} /><span>{t("settings")}</span></button></div></header>
      <div className="app-body">
      {error && <div className="error-banner"><CircleAlert size={18} /><span>{error}</span><button onClick={() => setError(null)}>{t("dismiss")}</button></div>}

      {brandMenuOpen && <div className="settings-backdrop" role="presentation" onMouseDown={() => setBrandMenuOpen(false)}><section className="brand-menu-modal" role="dialog" aria-modal="true" aria-labelledby="brand-menu-title" onMouseDown={(event) => event.stopPropagation()}><div className="settings-header brand-menu-header"><div><p className="eyebrow">{brandMenuCopy[language].eyebrow}</p><h2 id="brand-menu-title">{brandMenuCopy[language].title}</h2><p>{brandMenuCopy[language].description}</p></div><button className="settings-close" onClick={() => setBrandMenuOpen(false)} aria-label={t("close")}><X size={18} /></button></div><div className="brand-menu-links"><a className="brand-menu-link" href={repositoryUrl} target="_blank" rel="noreferrer" onClick={(event) => void handleExternalLink(event, repositoryUrl)}><span className="brand-link-icon github-icon"><Github size={21} /></span><span><strong>{brandMenuCopy[language].repository}</strong><small>{brandMenuCopy[language].repositoryDescription}</small></span><ExternalLink size={16} /></a><a className="brand-menu-link donation-link" href={donationUrl} target="_blank" rel="noreferrer" onClick={(event) => void handleExternalLink(event, donationUrl)}><span className="brand-link-icon donation-icon"><Heart size={21} /></span><span><strong>{brandMenuCopy[language].donate}</strong><small>{brandMenuCopy[language].donateDescription}</small></span><ExternalLink size={16} /></a></div><p className="license-notice">GNU AGPL v3 · {language === "es" ? "Sin garantia. El codigo fuente completo esta disponible en el repositorio." : "No warranty. Complete source code is available in the repository."}</p></section></div>}

      {settingsOpen && <div className="settings-backdrop" role="presentation" onMouseDown={() => setSettingsOpen(false)}><section className={`settings-modal ${settingsTab === "mcp" ? "settings-modal-mcp" : ""}`} role="dialog" aria-modal="true" aria-labelledby="settings-title" onMouseDown={(event) => event.stopPropagation()}><div className="settings-header"><div><p className="eyebrow">{t("preferences")}</p><h2 id="settings-title">{t("settingsTitle")}</h2><p>{t("settingsDescription")}</p></div><button className="settings-close" onClick={() => setSettingsOpen(false)} aria-label={t("close")}><X size={18} /></button></div><nav className="settings-tabs" role="tablist" aria-label={language === "es" ? "Secciones de configuración" : "Settings sections"}><button type="button" role="tab" aria-selected={settingsTab === "general"} className={settingsTab === "general" ? "active" : ""} onClick={() => setSettingsTab("general")}>{language === "es" ? "Preferencias" : "Preferences"}</button><button type="button" role="tab" aria-selected={settingsTab === "mcp"} className={settingsTab === "mcp" ? "active" : ""} onClick={() => setSettingsTab("mcp")}><Terminal size={15} />MCP</button></nav>{settingsTab === "general" ? <div className="settings-tab-content"><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Globe2 size={17} /></span><span><strong>{t("language")}</strong><small>{t("languageDescription")}</small></span></div><label className="language-select-wrap"><span className="sr-only">{t("language")}</span><select className="language-select" aria-label={t("language")} value={language} onChange={(event) => setLanguage(event.target.value as Language)}>{languageOptions.map((option) => <option value={option.value} key={option.value}>{option.nativeLabel} · {option.label}</option>)}</select></label></div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Palette size={17} /></span><span><strong>{t("visualStyle")}</strong><small>{t("visualStyleDescription")}</small></span></div><div className="settings-options"><button className={`preference-option ${visualStyle === "serene" ? "selected" : ""}`} onClick={() => setVisualStyle("serene")}><span><strong>{t("serene")}</strong><small>{t("sereneDescription")}</small></span>{visualStyle === "serene" && <Check size={16} />}</button><button className={`preference-option ${visualStyle === "contrast" ? "selected" : ""}`} onClick={() => setVisualStyle("contrast")}><span><strong>{t("contrast")}</strong><small>{t("contrastDescription")}</small></span>{visualStyle === "contrast" && <Check size={16} />}</button><button className={`preference-option ${visualStyle === "mono" ? "selected" : ""}`} onClick={() => setVisualStyle("mono")}><span><strong>{t("mono")}</strong><small>{t("monoDescription")}</small></span>{visualStyle === "mono" && <Check size={16} />}</button></div></div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><FolderOpen size={17} /></span><span><strong>{language === "es" ? "Resultados" : "Results"}</strong><small>{language === "es" ? "Define dónde se guardan los archivos procesados." : "Choose where processed files are saved."}</small></span></div>{outputSettings ? <><div className="output-folder-control"><span className="output-folder-path" title={outputSettings.output_folder}>{outputSettings.output_folder}</span><button className="secondary-button" onClick={() => void chooseOutputFolder()} disabled={savingOutputSettings}>{language === "es" ? "Cambiar" : "Change"}</button></div><label className="subfolder-option"><span><strong>{language === "es" ? "Crear subcarpetas por tipo" : "Create subfolders by type"}</strong><small>{language === "es" ? "Organiza los resultados en PDFs, Images, Texts y Words." : "Organizes results into PDFs, Images, Texts, and Words."}</small></span><input type="checkbox" checked={outputSettings.create_subfolders} disabled={savingOutputSettings} onChange={(event) => void saveOutputSettings({ ...outputSettings, create_subfolders: event.target.checked })} /></label>{outputSettingsError && <p className="settings-error" role="alert">{outputSettingsError}</p>}</> : <p className="settings-loading">{language === "es" ? "Conecta el motor para configurar los resultados." : "Connect the engine to configure results."}</p>}</div><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Sun size={17} /></span><span><strong>{t("theme")}</strong><small>{t("themeDescription")}</small></span></div><div className="settings-options two-columns"><button className={`preference-option ${theme === "light" ? "selected" : ""}`} onClick={() => setTheme("light")}><span><strong><Sun size={15} />{t("light")}</strong></span>{theme === "light" && <Check size={16} />}</button><button className={`preference-option ${theme === "dark" ? "selected" : ""}`} onClick={() => setTheme("dark")}><span><strong><Moon size={15} />{t("dark")}</strong></span>{theme === "dark" && <Check size={16} />}</button></div></div><StartupSettingsPanel language={language} /><div className="settings-group"><div className="settings-group-heading"><span className="settings-icon"><Maximize2 size={17} /></span><span><strong>{editorWindowCopy.title}</strong><small>{editorWindowCopy.description}</small></span></div><div className="settings-options"><button className={`preference-option ${editorWindowMode === "dynamic" ? "selected" : ""}`} onClick={() => setEditorWindowMode("dynamic")}><span><strong>{editorWindowCopy.dynamic}</strong><small>{editorWindowCopy.dynamicDescription}</small></span>{editorWindowMode === "dynamic" && <Check size={16} />}</button><button className={`preference-option ${editorWindowMode === "maximized" ? "selected" : ""}`} onClick={() => setEditorWindowMode("maximized")}><span><strong>{editorWindowCopy.maximized}</strong><small>{editorWindowCopy.maximizedDescription}</small></span>{editorWindowMode === "maximized" && <Check size={16} />}</button><button className={`preference-option ${editorWindowMode === "unchanged" ? "selected" : ""}`} onClick={() => setEditorWindowMode("unchanged")}><span><strong>{editorWindowCopy.unchanged}</strong><small>{editorWindowCopy.unchangedDescription}</small></span>{editorWindowMode === "unchanged" && <Check size={16} />}</button></div></div></div> : <McpSettingsPanel language={language} engineConnected={engineState === "online"} />}</section></div>}

      {stage === "dashboard" && engineState === "offline" && <section className="engine-error-card"><CircleAlert size={30} /><div><p className="eyebrow">{t("engineUnavailableEyebrow")}</p><h2>{t("engineUnavailableTitle")}</h2><p>{t("engineUnavailableDescription")}</p>{diagnostics && <dl className="diagnostic-list"><div><dt>{t("catalog")}</dt><dd>{diagnostics.catalogCount} {t("tools")} · {t("audio")} {diagnostics.audioAvailable ? t("available") : t("unavailable")}</dd></div><div><dt>{t("bridge")}</dt><dd>{diagnostics.bridgeReady ? t("responded") : t("notConfirmed")}</dd></div><div><dt>{t("python")}</dt><dd title={diagnostics.pythonExecutable}>{diagnostics.pythonExecutable}</dd></div></dl>}</div><button className="primary-button" onClick={() => void loadTools()} disabled={loading}><RotateCcw size={17} />{t("retry")}</button></section>}

  {stage === "dashboard" && engineState === "online" && mode === "directed" && !selectedTool && <section className="workspace-card directed-tools-card"><div className="section-heading"><div><p className="eyebrow">{t("stepOne")}</p><h2>{t("chooseTool")}</h2></div><span className="tool-count">{toolCountLabel(tools.length)}</span></div><div className="guided-tools-scroll"><div className="tool-tabs" role="tablist" aria-label={t("fileTypes")}>{guidedCategories.map((category) => <button className={`tool-tab ${activeDirectedCategory === category ? "active" : ""}`} id={`tool-tab-${category}`} key={category} role="tab" aria-selected={activeDirectedCategory === category} aria-controls={`tool-panel-${activeDirectedCategory}`} onClick={() => setDirectedCategory(category)}>{categoryLabel(category)}</button>)}</div>{(() => { const categoryTools = guidedCatalog.filter((tool) => tool.category === activeDirectedCategory); const editors = categoryTools.filter((tool) => tool.execution_mode === "editor"); const tools = categoryTools.filter((tool) => tool.execution_mode !== "editor"); return <div className="guided-tool-groups" id={`tool-panel-${activeDirectedCategory}`} role="tabpanel" aria-labelledby={`tool-tab-${activeDirectedCategory}`}>{editors.length > 0 && <section className="guided-tool-group editor-group" aria-labelledby="guided-editors-heading"><div className="guided-tool-group-heading" id="guided-editors-heading"><span className="guided-tool-group-icon"><PenLine size={15} /></span><span><strong>{t("editors")}</strong><small>{toolCountLabel(editors.length)}</small></span></div><div className="tab-panel">{renderGuidedToolRows(editors)}</div></section>}{tools.length > 0 && <section className="guided-tool-group tools-group" aria-labelledby="guided-tools-heading"><div className="guided-tool-group-heading" id="guided-tools-heading"><span className="guided-tool-group-icon"><Layers3 size={15} /></span><span><strong>{t("tools")}</strong><small>{toolCountLabel(tools.length)}</small></span></div><div className="tab-panel">{renderGuidedToolRows(tools)}</div></section>}</div>; })()}</div></section>}
      {stage === "dashboard" && engineState === "online" && (mode === "automatic" || selectedTool) && <section className={`drop-card ${dragging ? "drag-active" : ""}`}><div className="drop-icon"><FolderOpen size={27} /></div><h2>{selectedTool ? `${t("filesFor")} ${toolCopy(selectedTool).label}` : t("dragFiles")}</h2><p>{selectedTool ? `${selectedTool.extensions.join(", ")} · ${selectedTool.min_files}${selectedTool.max_files ? `–${selectedTool.max_files}` : "+"} ${selectedTool.min_files === 1 && selectedTool.max_files === 1 ? t("fileSingular") : t("filePlural")}` : t("selectFilesHint")}</p><button className="primary-button" onClick={() => void pickFiles()} disabled={loading || engineState !== "online"}><FileInput size={18} />{selectedTool?.operation_id === "pdf_editor" ? (language === "es" ? "Elegir otro PDF" : "Choose another PDF") : t("selectFiles")}</button><div className="drop-hint"><Settings2 size={15} /> {t("dropHint")}</div>{selectedTool?.operation_id === "pdf_editor" && selectedFiles.length > 0 && <button className="secondary-button" onClick={() => void acceptForTool(selectedTool, selectedFiles)} disabled={loading}><FileText size={16} />{language === "es" ? `Abrir ${fileName(selectedFiles[0])}` : `Open ${fileName(selectedFiles[0])}`}</button>}{!selectedTool && youtubeTool && <form className="youtube-quick-action" onSubmit={(event) => { event.preventDefault(); startYoutubeFromAutomatic(); }}><div className="youtube-quick-heading"><ExternalLink size={15} /><span><strong>{language === "es" ? "¿Tienes un enlace de video?" : "Have a video link?"}</strong><small>{language === "es" ? "Pega aquí una URL compatible para descargarlo." : "Paste a supported URL here to download it."}</small></span></div><div className="youtube-quick-controls"><input type="url" value={youtubeUrl} onChange={(event) => setYoutubeUrl(event.target.value)} placeholder="https://…" aria-label={getParameterLabel("url", language)} /><button className="secondary-button" type="submit" disabled={loading || !youtubeUrl.trim()}>{language === "es" ? "Usar URL" : "Use URL"}</button></div></form>}{!selectedTool && recentTools.length > 0 && <section className="recent-tools-panel" aria-label={language === "es" ? "Herramientas recientes" : "Recent tools"}><div className="recent-tools-heading"><span className="settings-icon"><RotateCcw size={16} /></span><span><strong>{language === "es" ? "Herramientas recientes" : "Recent tools"}</strong><small>{language === "es" ? "Acceso rápido a las que usaste últimamente." : "Quick access to tools you used recently."}</small></span></div><div className="recent-tools-list">{recentTools.map((tool) => <button className="recent-tool-button" key={tool.operation_id} onClick={() => chooseRecentTool(tool)}><span className="tool-symbol">{tool.execution_mode === "editor" ? <PenLine size={16} /> : <Layers3 size={16} />}</span><span>{toolCopy(tool).label}</span><ArrowRight size={15} /></button>)}</div></section>}{selectedTool?.operation_id === "pdf_editor" && <section className="recent-tools-panel saved-pdf-drafts" aria-label={language === "es" ? "Progreso PDF guardado" : "Saved PDF progress"}><div className="recent-tools-heading"><span className="settings-icon"><FileText size={16} /></span><span><strong>{language === "es" ? "PDF con progreso guardado" : "PDFs with saved progress"}</strong><small>{language === "es" ? "Continúa donde lo dejaste." : "Continue where you left off."}</small></span></div>{savedPdfDrafts.length ? <div className="recent-tools-list">{savedPdfDrafts.map((draft) => <button className="recent-tool-button saved-pdf-draft-button" key={`${draft.path}:${draft.fingerprint}`} onClick={() => void acceptForTool(selectedTool, [draft.path])} disabled={loading}><span className="tool-symbol"><FileText size={16} /></span><span><strong>{fileName(draft.path)}</strong><small>{draft.savedAt ? new Date(draft.savedAt).toLocaleString(language) : (language === "es" ? "Guardado localmente" : "Saved locally")}</small></span><ArrowRight size={15} /></button>)}</div> : <p className="recent-tools-empty">{language === "es" ? "Aún no tienes progreso PDF guardado. Abre un archivo y guárdalo con Ctrl+S." : "No saved PDF progress yet. Open a file and press Ctrl+S to save it."}</p>}</section>}</section>}

      {stage === "tools" && <section className="workspace-card"><div className="section-heading"><div><p className="eyebrow">{t("stepTwo")}</p><h2>{t("compatibleTools")}</h2></div><span className="tool-count">{toolCountLabel(compatibleTools.length)}</span></div><div className="file-strip">{selectedFiles.map((path) => <span key={path}><FileText size={14} />{fileName(path)}</span>)}</div>{categories.length ? <div className="tool-grid">{categories.map((category) => <div className="category-group" key={category}><p className="category-label">{categoryLabel(category)}</p>{compatibleTools.filter((tool) => tool.category === category).map((tool) => { const copy = toolCopy(tool); return <button className="tool-row" key={tool.operation_id} onClick={() => chooseTool(tool)}><span className="tool-symbol"><Layers3 size={18} /></span><span><strong>{copy.label}</strong><small>{copy.description}</small></span><ArrowRight size={17} /></button>; })}</div>)}</div> : <div className="empty-state"><CircleAlert size={22} /><p>{t("noCompatible")}</p></div>}<div className="directed-next"><button className="secondary-button" onClick={resetFlow}><ArrowLeft size={16} />{t("changeFiles")}</button><span>{t("selectToolToContinue")}</span></div></section>}

      {stage === "config" && selectedTool && <section className="workspace-card config-card"><div className="section-heading"><div><p className="eyebrow">{t("stepThree")} · {toolCopy(selectedTool).category}</p><h2>{toolCopy(selectedTool).label}</h2><p className="section-description">{toolCopy(selectedTool).description}</p></div><span className="tool-symbol large-symbol"><Settings2 size={20} /></span></div><div className="file-strip">{selectedFiles.map((path) => <span key={path}><FileText size={14} />{fileName(path)}</span>)}</div>{selectedTool.operation_id === "crop_image" && <section className="crop-editor" aria-live="polite"><div className="crop-editor-heading"><div><p className="eyebrow">{cropCopy.title}</p><p className="crop-editor-description">{cropCopy.description}</p></div>{cropPreview && <span className="crop-original-size">{cropCopy.dimensions} · {cropPreview.width} × {cropPreview.height}px</span>}</div>{cropPreviewLoading && <div className="crop-preview-status"><LoaderCircle size={16} className="spin" />{cropCopy.loading}</div>}{!cropPreviewLoading && cropPreviewError && <div className="crop-preview-status crop-preview-status-error"><CircleAlert size={16} /><span><strong>{cropCopy.error}</strong><small>{cropPreviewError}</small></span></div>}{cropPreview && <CropPreview preview={cropPreview} crop={cropRect} language={language} onCropChange={(next) => setParameters((current) => ({ ...current, ...next }))} />}{cropPreview && <p className="crop-selection-readout">X {Math.round(cropRect.x)} · Y {Math.round(cropRect.y)} · {Math.round(cropRect.width)} × {Math.round(cropRect.height)} px</p>}</section>}{videoDependencyPanel}{selectedTool.operation_id === "audio_to_text" && <section className="dependency-checker" aria-live="polite"><div className="dependency-heading"><div><p className="eyebrow">{audioCopy.eyebrow}</p><h3>{audioCopy.title}</h3><p>{audioCopy.description}</p></div>{audioDependencyState?.ok && <CircleCheck size={22} className="dependency-ready-icon" />}</div>{checkingAudioDependencies ? <div className="dependency-loading"><LoaderCircle size={16} className="spin" />{audioCopy.refresh}…</div> : <div className="dependency-list">{(audioDependencyState?.dependencies || [{ id: "whisper", installed: false, details: "", installable: true }, { id: "ffmpeg", installed: false, details: "", installable: true }]).map((dependency) => <div className={`dependency-row ${dependency.installed ? "installed" : "missing"}`} key={dependency.id}><span className="dependency-status">{dependency.installed ? <Check size={15} /> : <CircleAlert size={15} />}</span><span><strong>{dependency.id === "whisper" ? "Whisper" : "FFmpeg"}</strong><small>{dependency.installed ? audioCopy.installed : audioCopy.missing}</small></span></div>)}</div>}{audioDependencyState?.ok ? <p className="dependency-ready"><CircleCheck size={15} />{audioCopy.ready}</p> : <div className="dependency-actions">{audioDependencyState?.installable !== false ? <button className="primary-button" onClick={() => void installAudio()} disabled={installingAudioDependencies || checkingAudioDependencies}>{installingAudioDependencies ? <><LoaderCircle size={16} className="spin" />{audioCopy.installing}</> : <><Wrench size={16} />{audioCopy.install}</>}</button> : <p className="dependency-unavailable">{audioCopy.unavailable}</p>}<button className="secondary-button" onClick={() => void refreshAudioDependencies()} disabled={installingAudioDependencies || checkingAudioDependencies}><RotateCcw size={15} />{audioCopy.refresh}</button></div>}</section>}{selectedTool.operation_id !== "audio_to_text" && (toolCopy(selectedTool).dependency || selectedTool.dependency_hint) && <p className="inline-hint"><CircleAlert size={15} /> {toolCopy(selectedTool).dependency || selectedTool.dependency_hint}</p>}<div className="config-form">{selectedTool.parameters.length ? selectedTool.parameters.map((name) => <label key={name}><span>{getParameterLabel(name, language)}</span>{renderParameter(name)}</label>) : <div className="no-params"><Check size={18} /> {t("noConfig")}</div>}</div><div className="directed-next"><button className="secondary-button" onClick={() => setStage(mode === "automatic" ? "tools" : "dashboard")}><ArrowLeft size={16} />{t("back")}</button><button className="primary-button" onClick={() => void runOperation()} disabled={running || engineState !== "online" || !audioReady || !videoReady}><Play size={17} />{t("execute")}</button></div></section>}

      {stage === "processing" && <section className="workspace-card processing-card"><div className="processing-icon"><LoaderCircle size={28} className="spin" /></div><p className="eyebrow accent">{t("processing")}</p><h2>{selectedTool ? toolCopy(selectedTool).label : t("processing")}</h2><p className="hero-copy">{t("engineWorking")}</p><button className="secondary-button console-toggle" onClick={() => setConsoleVisible((visible) => !visible)}><Terminal size={15} />{consoleVisible ? t("hideConsole") : t("showConsole")}</button>{consoleVisible && <pre className="process-console" aria-live="polite">{consoleLines.length ? consoleLines.join("\n") : t("waitingProcess")}</pre>}<div className="progress-track"><span style={{ width: `${progress}%` }} /></div><div className="progress-meta"><span>{progress}% {t("completedPercent")}</span><button className="secondary-button danger-button" onClick={() => void cancelRunningOperation()} disabled={!running || cancelRequested}>{cancelRequested ? <LoaderCircle size={14} className="spin" /> : <Square size={14} />}{cancelRequested ? (language === "es" ? "Cancelando…" : "Cancelling…") : t("cancel")}</button></div></section>}

      {stage === "results" && <section className="workspace-card results-card"><div className="processing-icon success-icon"><CircleCheck size={28} /></div><p className="eyebrow accent">{t("processCompleted")}</p><h2>{t("filesReady")}</h2><p className="hero-copy">{outputs.length} {t("resultsGenerated")} {selectedTool ? toolCopy(selectedTool).label : ""}.</p><div className="output-list">{outputs.map((path) => <div key={path} className="output-row"><button type="button" className="output-file-main" onClick={() => void openOutput(path)} title={t("openFile")}><FileText size={18} /><span>{fileName(path)}<small>{path}</small></span></button><div className="output-actions"><button type="button" className="output-action" onClick={() => void openOutputFolder(path)} title={t("openFolder")} aria-label={`${t("openFolder")}: ${fileName(path)}`}><FolderOpen size={17} /></button><button type="button" className="output-action" onClick={() => void openOutput(path)} title={t("openFile")} aria-label={`${t("openFile")}: ${fileName(path)}`}><ExternalLink size={16} /></button></div></div>)}</div><div className="directed-next"><button className="secondary-button" onClick={resetFlow}><RotateCcw size={16} />{t("processMore")}</button>{outputs[0] && <button className="primary-button" onClick={() => void openOutputFolder(outputs[0])}><FolderOpen size={17} />{t("openFolder")}</button>}</div></section>}

      </div>
      <footer className="footer-note"><LoaderCircle size={14} /> {engineState === "online" ? t("connectedFlow") : t("offlineFlow")}</footer>
    </main>
  );
}

export default App;
