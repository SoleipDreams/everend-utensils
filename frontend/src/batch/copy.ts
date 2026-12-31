import type { Language } from "../i18n";
import type { BatchMode, FileKind } from "./logic";
import { german } from "./locales/de";
import { french } from "./locales/fr";
import { italian } from "./locales/it";
import { japanese } from "./locales/ja";
import { korean } from "./locales/ko";
import { portuguese } from "./locales/pt";
import { russian } from "./locales/ru";
import { chinese } from "./locales/zh";

const english = {
  files: (count: number) => `${count} ${count === 1 ? "file" : "files"}`,
  listLabel: "Selected files", addFiles: "Add files", addFolder: "Add folder", chooseFolder: "Choose folder", clear: "Clear list",
  sort: "Sort by name", remove: (name: string) => `Remove ${name}`, up: (name: string) => `Move ${name} up`, down: (name: string) => `Move ${name} down`,
  dropMore: "Drop more files or folders here to add them.",
  plan: (mode: BatchMode, count: number) => mode === "combine"
    ? `${count === 1 ? "The file" : `The ${count} files`} will be saved as a single file, in this order.`
    : count === 1 ? "1 file will be processed." : `${count} files will be processed separately. If one fails, the rest continue.`,
  needMore: (minimum: number) => `Add at least ${minimum} files to continue.`,
  noFilesFound: "No usable files were found in that selection.",
  skipped: (count: number) => `${count} ${count === 1 ? "item was" : "items were"} left out because this app or tool cannot open ${count === 1 ? "it" : "them"}.`,
  truncated: "The folder has too many files, so only the first ones were added.",
  mixedTitle: "These files are of different types", mixedDescription: "No single tool can handle all of them together. Choose which ones to continue with:",
  unsupportedTitle: "Some files cannot be used", unsupportedDescription: "Continue with the ones that this app can open:",
  continueWith: (kind: FileKind, count: number) => `Continue with ${count} ${({ pdf: count === 1 ? "PDF" : "PDFs", image: count === 1 ? "image" : "images", audio: count === 1 ? "audio file" : "audio files", video: count === 1 ? "video" : "videos", other: "other files" })[kind]}`,
  progress: (done: number, total: number) => `${done} of ${total}`, progressLabel: "Progress by file",
  pending: "Waiting", running: "Processing", completed: "Done", failed: "Failed", notProcessed: "Not processed",
  summary: (done: number, total: number) => `${done} of ${total} files completed`,
  retry: (count: number) => `Retry the ${count} that did not finish`,
  noOutputs: "Finished without generating files.",
  stopped: "The process stopped before finishing. These are the files that were completed.",
  results: (count: number) => `${count} ${count === 1 ? "result" : "results"}`,
  groupByFile: "One folder per file", groupByFileHint: "Turn it off to put all results together in one folder.",
  skipDuplicates: "Skip repeated images", skipDuplicatesHint: "A logo that appears on every page is saved only once.",
  minSize: "Small images", minSizeOptions: [[0, "Extract all"], [32, "Skip icons (under 32 px)"], [100, "Skip small ones (under 100 px)"], [300, "Only large ones (300 px or more)"]] as Array<[number, string]>,
  dpi: "Image quality", dpiOptions: [[100, "Screen · light files (100 dpi)"], [200, "Good · recommended (200 dpi)"], [300, "Print (300 dpi)"], [600, "Maximum · large files (600 dpi)"]] as Array<[number, string]>,
  compression: "Compression level", compressionOptions: [["light", "Light · keeps image quality"], ["balanced", "Balanced · recommended"], ["strong", "Strong · smallest file"]] as Array<[string, string]>,
  pageRanges: "Specific pages (optional)", pageRangesHint: "For example: 1-3, 5, 8-. If you fill this in, “Pages per file” is ignored.", pageRangesError: "Use numbers and ranges separated by commas, such as 1-3, 5, 8-.",
};

export type BatchCopy = typeof english;

const spanish: BatchCopy = {
  files: (count) => `${count} ${count === 1 ? "archivo" : "archivos"}`,
  listLabel: "Archivos seleccionados", addFiles: "Añadir archivos", addFolder: "Añadir carpeta", chooseFolder: "Elegir carpeta", clear: "Vaciar lista",
  sort: "Ordenar por nombre", remove: (name) => `Quitar ${name}`, up: (name) => `Subir ${name}`, down: (name) => `Bajar ${name}`,
  dropMore: "Arrastra aquí más archivos o carpetas para añadirlos.",
  plan: (mode, count) => mode === "combine"
    ? `${count === 1 ? "El archivo se guardará" : `Los ${count} archivos se unirán`} en uno solo, en este orden.`
    : count === 1 ? "Se procesará 1 archivo." : `Se procesarán ${count} archivos por separado. Si uno falla, los demás continúan.`,
  needMore: (minimum) => `Añade al menos ${minimum} archivos para continuar.`,
  noFilesFound: "No se encontraron archivos utilizables en esa selección.",
  skipped: (count) => count === 1 ? "Se omitió 1 elemento porque la app o esta herramienta no puede abrirlo." : `Se omitieron ${count} elementos porque la app o esta herramienta no puede abrirlos.`,
  truncated: "La carpeta tiene demasiados archivos; solo se añadieron los primeros.",
  mixedTitle: "Estos archivos son de tipos distintos", mixedDescription: "Ninguna herramienta puede trabajar con todos a la vez. Elige con cuáles continuar:",
  unsupportedTitle: "Algunos archivos no se pueden usar", unsupportedDescription: "Continúa con los que la app puede abrir:",
  continueWith: (kind, count) => `Continuar con ${count} ${({ pdf: "PDF", image: count === 1 ? "imagen" : "imágenes", audio: count === 1 ? "audio" : "audios", video: count === 1 ? "video" : "videos", other: "otros" })[kind]}`,
  progress: (done, total) => `${done} de ${total}`, progressLabel: "Progreso por archivo",
  pending: "En espera", running: "Procesando", completed: "Listo", failed: "Con error", notProcessed: "Sin procesar",
  summary: (done, total) => `${done} de ${total} archivos completados`,
  retry: (count) => count === 1 ? "Reintentar el que no terminó" : `Reintentar los ${count} que no terminaron`,
  noOutputs: "Terminó sin generar archivos.",
  stopped: "El proceso se detuvo antes de terminar. Estos son los archivos que sí se completaron.",
  results: (count) => `${count} ${count === 1 ? "resultado" : "resultados"}`,
  groupByFile: "Una carpeta por archivo", groupByFileHint: "Desactívalo para reunir todos los resultados en una sola carpeta.",
  skipDuplicates: "Omitir imágenes repetidas", skipDuplicatesHint: "Un logo que aparece en todas las páginas se guarda una sola vez.",
  minSize: "Imágenes pequeñas", minSizeOptions: [[0, "Extraer todas"], [32, "Omitir iconos (menos de 32 px)"], [100, "Omitir pequeñas (menos de 100 px)"], [300, "Solo grandes (300 px o más)"]],
  dpi: "Calidad de imagen", dpiOptions: [[100, "Pantalla · archivos ligeros (100 ppp)"], [200, "Buena · recomendada (200 ppp)"], [300, "Impresión (300 ppp)"], [600, "Máxima · archivos grandes (600 ppp)"]],
  compression: "Nivel de compresión", compressionOptions: [["light", "Ligera · conserva la calidad de las imágenes"], ["balanced", "Equilibrada · recomendada"], ["strong", "Fuerte · archivo más pequeño"]],
  pageRanges: "Páginas concretas (opcional)", pageRangesHint: "Por ejemplo: 1-3, 5, 8-. Si lo completas, se ignora «Páginas por archivo».", pageRangesError: "Usa números y rangos separados por comas, como 1-3, 5, 8-.",
};

const copies: Record<Language, BatchCopy> = {
  en: english, es: spanish, fr: french, de: german, pt: portuguese, it: italian, zh: chinese, ja: japanese, ko: korean, ru: russian,
};

export function batchCopy(language: Language): BatchCopy {
  return copies[language];
}
