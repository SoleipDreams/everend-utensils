import { useEffect, useState } from "react";
import { LoaderCircle, Undo2 } from "lucide-react";
import { requestBridge } from "../../bridge";
import type { Language } from "../../i18n";
import type { ReviewPanelProps } from "../panels";
import PatternInput from "../PatternInput";
import { useProposal } from "../useProposal";
import { renameCopy, type RenameCopy } from "./copy";
import "../review.css";

type Confidence = "high" | "medium" | "low";
const FACTS = ["date", "type", "number", "issuer"] as const;
type Facts = { kind?: string; ruc?: { value: string; confidence: Confidence } } & Partial<Record<(typeof FACTS)[number], { value: string; confidence: Confidence }>>;
type Item = { path: string; original: string; name: string; folder: string; keep: boolean; error: string | null; facts: Facts; source: "text" | "ocr" | "none"; notes: Array<{ code: string; message: string }> };
export type RenamePlan = { items: Item[]; name_pattern: string };
type Change = { path: string; from: string; to: string; problem: { code: string; message: string } | null };
type Recent = { rename_id: string; created_at: string; count: number; folder: string };

const PIECES = [["fecha", "date"], ["tipo", "type"], ["numero", "number"], ["emisor", "issuer"], ["original", "original"]] as const;
const noteKeys: Record<string, keyof RenameCopy> = { protected: "protected", no_text: "noText", ocr_unavailable: "noOcr", ambiguous_date: "ambiguous", not_enough: "keep" };
const problemKeys: Record<string, keyof RenameCopy> = { taken: "taken", missing: "missing", changed: "changed", busy: "busy", same: "same", invalid: "invalid" };

export default function RenamePanel({ files, parameters, language, onParameters, onReady }: ReviewPanelProps) {
  const copy = renameCopy(language);
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [skipped, setSkipped] = useState<string[]>([]);
  const [moved, setMoved] = useState(false);
  const { plan, current, waiting, progress, error } = useProposal<RenamePlan>("rename_by_content", files, { name_pattern: parameters.name_pattern, folders: parameters.folders ?? "none" });

  const nameOf = (item: Item) => edited[item.path] ?? item.name;
  const chosen = plan?.items.filter((item) => !skipped.includes(item.path)) ?? [];
  const complete = chosen.length > 0 && chosen.every((item) => nameOf(item).trim());
  const ready = current && complete && !moved;
  // The names on screen are the ones that are used, without reading the documents again.
  const names = plan ? Object.fromEntries(chosen.map((item) => [item.path, [item.folder, nameOf(item).trim()].filter(Boolean).join("/")])) : undefined;
  const skip = plan?.items.filter((item) => skipped.includes(item.path)).map((item) => item.path);
  useEffect(() => { onParameters({ names, skip }); }, [JSON.stringify([names, skip])]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { onReady(ready); return () => onReady(false); }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps

  return <div className="review-panel">
    <section>
      <PatternInput label={copy.pattern} insert={copy.insert} value={String(parameters.name_pattern ?? plan?.name_pattern ?? "")} onChange={(value) => onParameters({ name_pattern: value })} pieces={PIECES.map(([piece, key]) => ({ piece, label: copy[key] }))} />
      <label className="review-field">{copy.folders}<select value={String(parameters.folders ?? "none")} onChange={(event) => onParameters({ folders: event.target.value })}><option value="none">{copy.none}</option><option value="year">{copy.year}</option><option value="issuer">{copy.byIssuer}</option></select></label>
      <p className="review-hint">{copy.copies}</p>
    </section>

    <p className="review-waiting" role="status">{waiting && <><LoaderCircle size={15} className="spin" aria-hidden="true" />{copy.analyzing}{progress > 0 && ` ${progress}%`}</>}</p>
    {error && <p className="review-message" data-kind="error" role="alert">{error}</p>}

    {plan && <section>
      <div className="review-scroll"><table className="review-table">
        <thead><tr><th scope="col">{copy.include}</th><th scope="col">{copy.oldName}</th><th scope="col">{copy.newName}</th><th scope="col">{copy.found}</th></tr></thead>
        <tbody>{plan.items.map((item) => {
          const out = skipped.includes(item.path);
          return <tr key={item.path} data-out={out}>
            <td><input type="checkbox" checked={!out} disabled={moved} aria-label={`${copy.include}: ${item.original}`} onChange={() => setSkipped((paths) => out ? paths.filter((path) => path !== item.path) : [...paths, item.path])} /></td>
            <td title={item.path}>{item.original}</td>
            <td><input value={nameOf(item)} disabled={out || moved} aria-label={`${copy.newName}: ${item.original}`} aria-invalid={!out && !nameOf(item).trim()} onChange={(event) => setEdited((all) => ({ ...all, [item.path]: event.target.value.replace(/[\\/]/g, "-") }))} />{item.folder && <small>{item.folder} /</small>}</td>
            <td><Found item={item} copy={copy} /></td>
          </tr>;
        })}</tbody>
      </table></div>
      {chosen.length > 0 && !complete && <p className="review-message" data-kind="error">{copy.writeName}</p>}
      {plan.items.some((item) => FACTS.some((key) => item.facts[key]?.confidence === "low")) && <p className="review-hint">{copy.lowHint}</p>}
    </section>}

    <Originals copy={copy} language={language} disabled={!current || !complete} moved={moved} onMoved={setMoved} scope={files.join("\n")} items={chosen.map((item) => ({ path: item.path, name: nameOf(item).trim() }))} />
  </div>;
}

function Found({ item, copy }: { item: Item; copy: RenameCopy }) {
  if (item.error) return <small className="review-problem">{copy.unreadable}: {item.error}</small>;
  const facts = [...FACTS.map((key) => [copy[key], item.facts[key]] as const), ["RUC", item.facts.ruc] as const].filter(([, fact]) => fact);
  return <>
    {facts.length > 0 ? <ul className="review-facts">{facts.map(([label, fact]) => <li key={label} data-confidence={fact!.confidence}>{label}: <strong>{fact!.value}</strong> <em>{copy[fact!.confidence]}</em></li>)}</ul> : !item.notes.length && <small>{copy.nothing}</small>}
    {item.source === "ocr" && <small>{copy.ocr}</small>}
    {item.notes.map((note) => <small key={note.code}>{noteKeys[note.code] ? copy[noteKeys[note.code]] : note.message}</small>)}
  </>;
}

/** Changing the real files is a separate choice, with its own confirmation, and can be undone after closing the app. */
function Originals({ items, scope, copy, language, disabled, moved, onMoved }: { items: Array<{ path: string; name: string }>; scope: string; copy: RenameCopy; language: Language; disabled: boolean; moved: boolean; onMoved: (moved: boolean) => void }) {
  const [checked, setChecked] = useState<Change[] | null>(null);
  const [result, setResult] = useState<{ title: string; items: Change[] } | null>(null);
  const [recent, setRecent] = useState<Recent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = async () => {
    const response = await requestBridge("list_renames").catch(() => null) as { renames?: Recent[] } | null;
    setRecent(response?.renames?.slice(0, 5) ?? []);
  };
  useEffect(() => { void refresh(); }, []);
  // What was checked is no longer what would be done.
  const wanted = JSON.stringify(items);
  useEffect(() => { setChecked(null); }, [wanted]);
  useEffect(() => { setResult(null); onMoved(false); }, [scope]); // eslint-disable-line react-hooks/exhaustive-deps

  async function call(command: string, payload: Record<string, unknown>, done: (changes: Change[], response: Record<string, unknown>) => void) {
    setBusy(true); setError(null);
    try {
      const response = await requestBridge(command, payload) as unknown as Record<string, unknown>;
      if (!response.ok) throw new Error(String(response.reason || copy.problem));
      done(response.items as Change[], response);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }
  const apply = () => call("rename_files", { items }, (changes, response) => {
    setChecked(null); setResult({ title: `${copy.renamed}: ${response.renamed}`, items: changes }); onMoved(Number(response.renamed) > 0); void refresh();
  });
  const undo = (id: string) => call("undo_rename", { rename_id: id }, (changes, response) => {
    setResult({ title: `${copy.undone}: ${response.restored}`, items: changes });
    if (!response.rename_id) onMoved(false);
    void refresh();
  });

  const possible = checked?.filter((change) => !change.problem).length ?? 0;
  return <section aria-label={copy.confirm}>
    {!checked && !moved && <div><button type="button" className="secondary-button" disabled={disabled || busy} onClick={() => void call("check_renames", { items }, (changes) => { setResult(null); setChecked(changes); })}>{copy.originals}</button><p className="review-hint">{copy.originalsHint}</p></div>}
    {error && <p className="review-message" data-kind="error" role="alert">{error}</p>}
    {checked && <div className="review-message" role="group" aria-label={copy.confirm}>
      <p>{copy.confirmHint}</p>
      <Changes items={checked} copy={copy} />
      <div className="review-row"><button type="button" className="primary-button" disabled={busy || !possible} onClick={() => void apply()}>{copy.confirm} ({possible})</button><button type="button" className="secondary-button" disabled={busy} onClick={() => setChecked(null)}>{copy.cancel}</button></div>
    </div>}
    {result && <div className="review-message" role="status"><strong>{result.title}</strong><Changes items={result.items} copy={copy} /></div>}
    {recent.length > 0 && <div><strong>{copy.recent}</strong><ul className="review-list">{recent.map((entry) => <li className="review-row" key={entry.rename_id}>
      <span title={entry.folder}>{new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(entry.created_at))} · {entry.folder.split(/[\\/]/).pop()} ({entry.count})</span>
      <button type="button" className="secondary-button" disabled={busy} onClick={() => void undo(entry.rename_id)}><Undo2 size={14} aria-hidden="true" />{copy.undo}</button>
    </li>)}</ul></div>}
  </section>;
}

function Changes({ items, copy }: { items: Change[]; copy: RenameCopy }) {
  return <ul className="review-list">{items.map((change) => <li key={change.path}>{change.from} → <strong>{change.to}</strong>{change.problem && <small className="review-problem"> {copy[problemKeys[change.problem.code] ?? "problem"]}</small>}</li>)}</ul>;
}
