import { ArrowRight, CircleAlert } from "lucide-react";
import type { Language } from "../i18n";
import type { Tool } from "../types";
import { batchCopy } from "./copy";
import { groupByKind } from "./logic";

/** Offers a way forward when no tool accepts the whole selection. */
export default function MixedFiles({ paths, tools, language, onChoose }: { paths: string[]; tools: Tool[]; language: Language; onChoose: (paths: string[]) => void }) {
  const copy = batchCopy(language);
  const usable = groupByKind(paths, tools).filter((group) => group.kind !== "other");
  if (!usable.length) return null;
  return (
    <div className="batch-mixed" role="status">
      <CircleAlert size={20} aria-hidden="true" />
      <div>
        <strong>{usable.length > 1 ? copy.mixedTitle : copy.unsupportedTitle}</strong>
        <p>{usable.length > 1 ? copy.mixedDescription : copy.unsupportedDescription}</p>
        <div className="batch-mixed-actions">
          {usable.map((group) => <button type="button" className="secondary-button" key={group.kind} onClick={() => onChoose(group.paths)}>{copy.continueWith(group.kind, group.paths.length)}<ArrowRight size={14} /></button>)}
        </div>
      </div>
    </div>
  );
}
