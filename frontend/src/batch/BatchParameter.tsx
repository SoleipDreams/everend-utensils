import type { Language } from "../i18n";
import { batchCopy } from "./copy";
import { validPageRanges } from "./logic";

const names = new Set(["group_by_file", "skip_duplicates", "min_size", "dpi", "compression", "page_ranges"]);
export function isBatchParameter(name: string): boolean { return names.has(name); }

type Props = { name: string; value: unknown; language: Language; onChange: (value: unknown) => void };

export default function BatchParameter({ name, value, language, onChange }: Props) {
  const copy = batchCopy(language);
  if (name === "group_by_file" || name === "skip_duplicates") {
    const [label, hint] = name === "group_by_file" ? [copy.groupByFile, copy.groupByFileHint] : [copy.skipDuplicates, copy.skipDuplicatesHint];
    return <label className="batch-check"><input type="checkbox" checked={value !== false} onChange={(event) => onChange(event.target.checked)} /><span><strong>{label}</strong><small>{hint}</small></span></label>;
  }
  if (name === "page_ranges") {
    const text = String(value ?? "");
    const valid = validPageRanges(text);
    return <label className="batch-field"><span>{copy.pageRanges}</span><input type="text" value={text} placeholder="1-3, 5, 8-" aria-invalid={!valid} aria-describedby="batch-page-ranges-hint" onChange={(event) => onChange(event.target.value)} /><small id="batch-page-ranges-hint" className={valid ? undefined : "batch-field-error"} aria-live="polite">{valid ? copy.pageRangesHint : copy.pageRangesError}</small></label>;
  }
  const [label, options]: [string, Array<[string | number, string]>] = name === "dpi"
    ? [copy.dpi, copy.dpiOptions]
    : name === "min_size" ? [copy.minSize, copy.minSizeOptions] : [copy.compression, copy.compressionOptions];
  return <label className="batch-field"><span>{label}</span><select value={String(value)} onChange={(event) => onChange(typeof options[0][0] === "number" ? Number(event.target.value) : event.target.value)}>{options.map(([option, caption]) => <option key={option} value={option}>{caption}</option>)}</select></label>;
}
