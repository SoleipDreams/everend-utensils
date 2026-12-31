import type { BatchCopy } from "../copy";

const rules = new Intl.PluralRules("fr");
/** French treats 0 and 1 as singular. */
const plural = (count: number, one: string, other: string) => rules.select(count) === "one" ? one : other;

export const french: BatchCopy = {
  files: (count) => `${count} ${plural(count, "fichier", "fichiers")}`,
  listLabel: "Fichiers sélectionnés", addFiles: "Ajouter des fichiers", addFolder: "Ajouter un dossier", chooseFolder: "Choisir un dossier", clear: "Vider la liste",
  sort: "Trier par nom", remove: (name) => `Retirer ${name}`, up: (name) => `Monter ${name}`, down: (name) => `Descendre ${name}`,
  dropMore: "Déposez ici d'autres fichiers ou dossiers pour les ajouter.",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "Le fichier sera enregistré en un seul fichier." : `Les ${count} fichiers seront réunis en un seul, dans cet ordre.`
    : count === 1 ? "1 fichier sera traité." : `${count} ${plural(count, "fichier sera traité", "fichiers seront traités séparément")}. Si l'un échoue, les autres continuent.`,
  needMore: (minimum) => `Ajoutez au moins ${minimum} ${plural(minimum, "fichier", "fichiers")} pour continuer.`,
  noFilesFound: "Aucun fichier utilisable n'a été trouvé dans cette sélection.",
  skipped: (count) => `${count} ${plural(count, "élément a été ignoré", "éléments ont été ignorés")} parce que l'application ou cet outil ne peut pas ${plural(count, "l'ouvrir", "les ouvrir")}.`,
  truncated: "Le dossier contient trop de fichiers ; seuls les premiers ont été ajoutés.",
  mixedTitle: "Ces fichiers sont de types différents", mixedDescription: "Aucun outil ne peut les traiter tous ensemble. Choisissez avec lesquels continuer :",
  unsupportedTitle: "Certains fichiers ne peuvent pas être utilisés", unsupportedDescription: "Continuez avec ceux que l'application peut ouvrir :",
  continueWith: (kind, count) => `Continuer avec ${count} ${({ pdf: "PDF", image: plural(count, "image", "images"), audio: plural(count, "fichier audio", "fichiers audio"), video: plural(count, "vidéo", "vidéos"), other: plural(count, "autre fichier", "autres fichiers") })[kind]}`,
  progress: (done, total) => `${done} sur ${total}`, progressLabel: "Progression par fichier",
  pending: "En attente", running: "Traitement", completed: "Terminé", failed: "Échec", notProcessed: "Non traité",
  summary: (done, total) => `Fichiers terminés : ${done} sur ${total}`,
  retry: (count) => count === 1 ? "Réessayer celui qui n'a pas abouti" : `Réessayer les ${count} qui n'ont pas abouti`,
  noOutputs: "Terminé sans générer de fichiers.",
  stopped: "Le traitement s'est arrêté avant la fin. Voici les fichiers qui ont bien été terminés.",
  results: (count) => `${count} ${plural(count, "résultat", "résultats")}`,
  groupByFile: "Un dossier par fichier", groupByFileHint: "Désactivez cette option pour réunir tous les résultats dans un seul dossier.",
  skipDuplicates: "Ignorer les images répétées", skipDuplicatesHint: "Un logo présent sur toutes les pages n'est enregistré qu'une fois.",
  minSize: "Petites images", minSizeOptions: [[0, "Tout extraire"], [32, "Ignorer les icônes (moins de 32 px)"], [100, "Ignorer les petites (moins de 100 px)"], [300, "Seulement les grandes (300 px ou plus)"]],
  dpi: "Qualité d'image", dpiOptions: [[100, "Écran · fichiers légers (100 ppp)"], [200, "Bonne · recommandée (200 ppp)"], [300, "Impression (300 ppp)"], [600, "Maximale · fichiers volumineux (600 ppp)"]],
  compression: "Niveau de compression", compressionOptions: [["light", "Légère · conserve la qualité des images"], ["balanced", "Équilibrée · recommandée"], ["strong", "Forte · fichier le plus petit"]],
  pageRanges: "Pages précises (facultatif)", pageRangesHint: "Par exemple : 1-3, 5, 8-. Si vous remplissez ce champ, « Pages par fichier » est ignoré.", pageRangesError: "Utilisez des numéros et des plages séparés par des virgules, comme 1-3, 5, 8-.",
};
