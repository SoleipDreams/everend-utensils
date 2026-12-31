import type { BatchCopy } from "../copy";

const plural = (count: number, one: string, other: string) => count === 1 ? one : other;

export const german: BatchCopy = {
  files: (count) => `${count} ${plural(count, "Datei", "Dateien")}`,
  listLabel: "Ausgewählte Dateien", addFiles: "Dateien hinzufügen", addFolder: "Ordner hinzufügen", chooseFolder: "Ordner auswählen", clear: "Liste leeren",
  sort: "Nach Name sortieren", remove: (name) => `${name} entfernen`, up: (name) => `${name} nach oben verschieben`, down: (name) => `${name} nach unten verschieben`,
  dropMore: "Ziehe weitere Dateien oder Ordner hierher, um sie hinzuzufügen.",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "Die Datei wird als eine einzige Datei gespeichert." : `Die ${count} Dateien werden in dieser Reihenfolge zu einer zusammengefügt.`
    : count === 1 ? "1 Datei wird verarbeitet." : `${count} Dateien werden einzeln verarbeitet. Wenn eine fehlschlägt, laufen die anderen weiter.`,
  needMore: (minimum) => `Füge mindestens ${minimum} ${plural(minimum, "Datei", "Dateien")} hinzu, um fortzufahren.`,
  noFilesFound: "In dieser Auswahl wurden keine verwendbaren Dateien gefunden.",
  skipped: (count) => count === 1 ? "1 Element wurde ausgelassen, weil die App oder dieses Werkzeug es nicht öffnen kann." : `${count} Elemente wurden ausgelassen, weil die App oder dieses Werkzeug sie nicht öffnen kann.`,
  truncated: "Der Ordner enthält zu viele Dateien, deshalb wurden nur die ersten hinzugefügt.",
  mixedTitle: "Diese Dateien haben unterschiedliche Typen", mixedDescription: "Kein Werkzeug kann alle zusammen verarbeiten. Wähle aus, mit welchen du weitermachen möchtest:",
  unsupportedTitle: "Einige Dateien können nicht verwendet werden", unsupportedDescription: "Mach mit denen weiter, die die App öffnen kann:",
  continueWith: (kind, count) => `Mit ${count} ${({ pdf: plural(count, "PDF", "PDFs"), image: plural(count, "Bild", "Bildern"), audio: plural(count, "Audiodatei", "Audiodateien"), video: plural(count, "Video", "Videos"), other: plural(count, "anderen Datei", "anderen Dateien") })[kind]} fortfahren`,
  progress: (done, total) => `${done} von ${total}`, progressLabel: "Fortschritt pro Datei",
  pending: "Wartet", running: "Wird verarbeitet", completed: "Fertig", failed: "Fehlgeschlagen", notProcessed: "Nicht verarbeitet",
  summary: (done, total) => `${done} von ${total} Dateien abgeschlossen`,
  retry: (count) => count === 1 ? "Die nicht abgeschlossene Datei erneut versuchen" : `Die ${count} nicht abgeschlossenen Dateien erneut versuchen`,
  noOutputs: "Abgeschlossen, ohne Dateien zu erzeugen.",
  stopped: "Der Vorgang wurde vor dem Ende angehalten. Diese Dateien wurden fertiggestellt.",
  results: (count) => `${count} ${plural(count, "Ergebnis", "Ergebnisse")}`,
  groupByFile: "Ein Ordner pro Datei", groupByFileHint: "Deaktiviere dies, um alle Ergebnisse in einem Ordner zu sammeln.",
  skipDuplicates: "Wiederholte Bilder überspringen", skipDuplicatesHint: "Ein Logo, das auf jeder Seite vorkommt, wird nur einmal gespeichert.",
  minSize: "Kleine Bilder", minSizeOptions: [[0, "Alle extrahieren"], [32, "Symbole überspringen (unter 32 px)"], [100, "Kleine überspringen (unter 100 px)"], [300, "Nur große (ab 300 px)"]],
  dpi: "Bildqualität", dpiOptions: [[100, "Bildschirm · kleine Dateien (100 dpi)"], [200, "Gut · empfohlen (200 dpi)"], [300, "Druck (300 dpi)"], [600, "Maximal · große Dateien (600 dpi)"]],
  compression: "Komprimierungsstufe", compressionOptions: [["light", "Leicht · erhält die Bildqualität"], ["balanced", "Ausgewogen · empfohlen"], ["strong", "Stark · kleinste Datei"]],
  pageRanges: "Bestimmte Seiten (optional)", pageRangesHint: "Zum Beispiel: 1-3, 5, 8-. Wenn du das ausfüllst, wird „Seiten pro Datei“ ignoriert.", pageRangesError: "Verwende Zahlen und Bereiche, durch Kommas getrennt, z. B. 1-3, 5, 8-.",
};
