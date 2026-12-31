import { X } from "lucide-react";
import type { EditorLabels } from "./labels";

export type ExportWarning = { page: number | null; object_id: string | null; code: string; message: string; font?: string; replacement?: string; characters?: string };

/** The person chose what to do with the signatures before exporting, so that is not repeated. */
const KNOWN = new Set(["signatures_removed"]);

export function shownWarnings(warnings: ExportWarning[] | undefined) {
  const seen = new Set<string>();
  return (warnings || []).filter((item) => {
    const key = `${item.page}|${item.message}`;
    if (KNOWN.has(item.code) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function warningText(warning: ExportWarning, c: EditorLabels) {
  const templates: Record<string, string> = {
    font_substituted: c.warnFont, letters_substituted: c.warnLetters, text_expanded: c.warnExpanded, text_shrunk: c.warnShrunk, text_not_visible: c.warnInvisible,
    text_not_searchable: c.warnSearch, complex_script: c.warnScript, image_ambiguous: c.warnImageAmbiguous, opacity_limited: c.warnImageOpacity,
    image_outside_page: c.warnImageOutside, proportion_kept: c.warnImageProportion, image_still_in_file: c.warnImageKept,
  };
  const template = templates[warning.code] || warning.message;
  return template.replace(/\{(font|replacement|characters)\}/g, (_, name: "font" | "replacement" | "characters") => warning[name] || "");
}

/** What had to be adjusted, with a way to go and look at each place. */
export function ExportWarnings({ warnings, onGo, onClose, labels: c }: { warnings: ExportWarning[]; onGo: (warning: ExportWarning) => void; onClose: () => void; labels: EditorLabels }) {
  return <section className="export-warnings" aria-label={c.warningsTitle}>
    <header><strong>{c.warningsTitle}</strong><button className="icon-button" aria-label={`${c.close}: ${c.warningsTitle}`} title={c.close} onClick={onClose}><X size={16} /></button></header>
    <ul>{warnings.map((warning, index) => <li key={index}>
      {warning.page ? <button className="secondary-button compact" onClick={() => onGo(warning)}>{c.pageName} {warning.page}</button> : <span />}
      <span>{warningText(warning, c)}</span>
    </li>)}</ul>
  </section>;
}
