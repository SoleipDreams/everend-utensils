import type { BatchCopy } from "../copy";

const plural = (count: number, one: string, other: string) => count === 1 ? one : other;

export const italian: BatchCopy = {
  files: (count) => `${count} file`,
  listLabel: "File selezionati", addFiles: "Aggiungi file", addFolder: "Aggiungi cartella", chooseFolder: "Scegli cartella", clear: "Svuota elenco",
  sort: "Ordina per nome", remove: (name) => `Rimuovi ${name}`, up: (name) => `Sposta su ${name}`, down: (name) => `Sposta giù ${name}`,
  dropMore: "Trascina qui altri file o cartelle per aggiungerli.",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "Il file verrà salvato come un unico file." : `I ${count} file verranno uniti in uno solo, in quest'ordine.`
    : count === 1 ? "Verrà elaborato 1 file." : `${count} file verranno elaborati separatamente. Se uno non riesce, gli altri continuano.`,
  needMore: (minimum) => `Aggiungi almeno ${minimum} file per continuare.`,
  noFilesFound: "Nessun file utilizzabile trovato in questa selezione.",
  skipped: (count) => count === 1 ? "1 elemento è stato escluso perché l'app o questo strumento non può aprirlo." : `${count} elementi sono stati esclusi perché l'app o questo strumento non può aprirli.`,
  truncated: "La cartella contiene troppi file, quindi sono stati aggiunti solo i primi.",
  mixedTitle: "Questi file sono di tipi diversi", mixedDescription: "Nessuno strumento può lavorare con tutti insieme. Scegli con quali continuare:",
  unsupportedTitle: "Alcuni file non possono essere usati", unsupportedDescription: "Continua con quelli che l'app può aprire:",
  continueWith: (kind, count) => `Continua con ${count} ${({ pdf: "PDF", image: plural(count, "immagine", "immagini"), audio: "file audio", video: "video", other: plural(count, "altro file", "altri file") })[kind]}`,
  progress: (done, total) => `${done} di ${total}`, progressLabel: "Avanzamento per file",
  pending: "In attesa", running: "Elaborazione", completed: "Fatto", failed: "Con errore", notProcessed: "Non elaborato",
  summary: (done, total) => `${done} di ${total} file completati`,
  retry: (count) => count === 1 ? "Riprova quello non terminato" : `Riprova i ${count} non terminati`,
  noOutputs: "Completato senza generare file.",
  stopped: "Il processo si è interrotto prima della fine. Questi sono i file completati.",
  results: (count) => `${count} ${plural(count, "risultato", "risultati")}`,
  groupByFile: "Una cartella per file", groupByFileHint: "Disattivala per riunire tutti i risultati in una sola cartella.",
  skipDuplicates: "Salta le immagini ripetute", skipDuplicatesHint: "Un logo presente in tutte le pagine viene salvato una sola volta.",
  minSize: "Immagini piccole", minSizeOptions: [[0, "Estrai tutte"], [32, "Salta le icone (meno di 32 px)"], [100, "Salta le piccole (meno di 100 px)"], [300, "Solo le grandi (300 px o più)"]],
  dpi: "Qualità dell'immagine", dpiOptions: [[100, "Schermo · file leggeri (100 dpi)"], [200, "Buona · consigliata (200 dpi)"], [300, "Stampa (300 dpi)"], [600, "Massima · file grandi (600 dpi)"]],
  compression: "Livello di compressione", compressionOptions: [["light", "Leggera · mantiene la qualità delle immagini"], ["balanced", "Bilanciata · consigliata"], ["strong", "Forte · file più piccolo"]],
  pageRanges: "Pagine specifiche (facoltativo)", pageRangesHint: "Per esempio: 1-3, 5, 8-. Se lo compili, «Pagine per file» viene ignorato.", pageRangesError: "Usa numeri e intervalli separati da virgole, come 1-3, 5, 8-.",
};
