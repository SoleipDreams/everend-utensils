import { History } from "lucide-react";
import type { Language } from "../i18n";
import type { EditorLabels } from "./labels";
import type { PdfEditorDocument } from "./types";

/** Saved changes that were applied when the PDF was opened. */
export type Recovered = { document: PdfEditorDocument; savedAt: string; away: boolean };

export function RecoveredNotice({ recovered, language, labels: c, onContinue, onSwitch }: {
  recovered: Recovered; language: Language; labels: EditorLabels; onContinue: () => void; onSwitch: () => void;
}) {
  const date = new Date(recovered.savedAt);
  const text = recovered.away ? c.recoveredAway
    : Number.isNaN(date.getTime()) ? c.recoveredUndated
      : c.recovered.replace("{date}", new Intl.DateTimeFormat(language, { dateStyle: "long", timeStyle: "short" }).format(date));
  return <div className="editor-recovered" role="status">
    <History size={16} aria-hidden /><span>{text}</span>
    <button className="secondary-button compact" onClick={onSwitch}>{recovered.away ? c.recoveredBack : c.recoveredOriginal}</button>
    {!recovered.away && <button className="primary-button compact" onClick={onContinue}>{c.recoveredContinue}</button>}
  </div>;
}
