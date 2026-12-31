import { useEffect, useRef } from "react";
import { CircleAlert, CircleCheck, Clock, LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";
import type { Language } from "../i18n";
import type { BatchItem } from "../types";
import { SignatureResult } from "../signatures/SignatureList";
import { localizeSigningError } from "../signatures/signingCopy";
import { batchCopy } from "./copy";
import { baseName, repeatedFolders } from "./logic";

function ItemName({ path, folders }: { path: string; folders: Map<string, string> }) {
  return <>{baseName(path)}{folders.get(path) && <small> · {folders.get(path)}</small>}</>;
}

function StatusIcon({ status }: { status: BatchItem["status"] }) {
  if (status === "completed") return <CircleCheck size={16} aria-hidden="true" />;
  if (status === "failed") return <CircleAlert size={16} aria-hidden="true" />;
  if (status === "running") return <LoaderCircle size={16} className="spin" aria-hidden="true" />;
  return <Clock size={16} aria-hidden="true" />;
}

export function BatchProgress({ items, language }: { items: BatchItem[]; language: Language }) {
  const copy = batchCopy(language);
  const folders = repeatedFolders(items.map((item) => item.input));
  const runningRef = useRef<HTMLLIElement>(null);
  const runningIndex = items.findIndex((item) => item.status === "running");
  const done = items.filter((item) => item.status === "completed" || item.status === "failed").length;
  useEffect(() => { runningRef.current?.scrollIntoView?.({ block: "nearest" }); }, [runningIndex]);
  return (
    <section className="batch-progress" aria-label={copy.progressLabel}>
      <strong aria-live="polite">{copy.progress(done, items.length)}</strong>
      <ol className="batch-file-list">
        {items.map((item, index) => (
          <li key={`${index}-${item.input}`} ref={index === runningIndex ? runningRef : undefined} className={`batch-item-${item.status}`}>
            <StatusIcon status={item.status} />
            <span className="batch-file-name" title={item.input}><ItemName path={item.input} folders={folders} />{item.error && <small className="batch-item-error">{localizeSigningError(item.error, language)}</small>}</span>
            <small>{copy[item.status]}</small>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function BatchResults({ items, language, emptyText, renderOutput }: { items: BatchItem[]; language: Language; emptyText?: string | null; renderOutput: (path: string) => ReactNode }) {
  const copy = batchCopy(language);
  const folders = repeatedFolders(items.map((item) => item.input));
  const failures = items.filter((item) => item.status !== "completed");
  const completed = items.filter((item) => item.status === "completed");
  return (
    <div className="batch-results">
      <p className="batch-results-summary" role="status">{copy.summary(completed.length, items.length)}</p>
      {failures.length > 0 && <ul className="batch-failures">
        {failures.map((item, index) => <li key={`${index}-${item.input}`}><CircleAlert size={16} aria-hidden="true" /><span><strong title={item.input}><ItemName path={item.input} folders={folders} /></strong><small>{(item.error && localizeSigningError(item.error, language)) || (item.status === "failed" ? copy.failed : copy.notProcessed)}</small></span></li>)}
      </ul>}
      {completed.map((item, index) => (
        <details key={`${index}-${item.input}`} open={completed.length <= 3}>
          <summary><CircleCheck size={16} aria-hidden="true" /><span title={item.input}><ItemName path={item.input} folders={folders} /></span><small>{copy.results(item.output_files.length)}</small></summary>
          {item.output_files.length ? <div className="output-list">{item.output_files.map(renderOutput)}</div> : <p>{emptyText || copy.noOutputs}</p>}
          <SignatureResult details={item} language={language} />
        </details>
      ))}
    </div>
  );
}
