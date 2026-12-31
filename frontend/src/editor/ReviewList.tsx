import { useEffect, useState } from "react";
import type { EditorLabels } from "./labels";
import { matchKey, type TextMatch } from "./textEdits";

/** Rows drawn at once. A word can appear thousands of times in a long document. */
const STEP = 200;

/** Matches with their context, to decide which ones are replaced. */
export function ReviewList({ matches, skipped, current, replacement, pageNumber, onToggle, onGo, labels: c }: {
  matches: TextMatch[]; skipped: ReadonlySet<string>; current: number; replacement: string; pageNumber: (pageId: string) => number;
  onToggle: (matches: TextMatch[], accept: boolean) => void; onGo: (index: number) => void; labels: EditorLabels;
}) {
  const [limit, setLimit] = useState(STEP);
  useEffect(() => { if (current >= limit) setLimit(Math.ceil((current + 1) / STEP) * STEP); }, [current, limit]);
  return <section className="find-review" aria-label={c.reviewMatches}>
    <div className="find-review-actions">
      <button className="secondary-button compact" onClick={() => onToggle(matches, true)}>{c.acceptAll}</button>
      <button className="secondary-button compact" onClick={() => onToggle(matches, false)}>{c.skipAll}</button>
    </div>
    <ul>{matches.slice(0, limit).map((match, index) => {
      const accepted = !match.locked && !skipped.has(matchKey(match));
      const page = `${c.pageName} ${pageNumber(match.pageId)}`;
      return <li key={matchKey(match)} title={match.locked ? c.textLocked : undefined} className={`${index === current ? "current" : ""} ${accepted ? "" : "skipped"}`}>
        <input type="checkbox" disabled={match.locked} checked={accepted} aria-label={`${c.acceptMatch}: ${page}, ${match.before || ""}${match.found || ""}${match.after || ""}`} onChange={(event) => onToggle([match], event.target.checked)} />
        <button onClick={() => onGo(index)} aria-current={index === current || undefined}><small>{page}</small><span>{match.before}<del>{match.found}</del>{accepted && <ins>{replacement}</ins>}{match.after}</span></button>
      </li>;
    })}</ul>
    {matches.length > limit && <button className="secondary-button compact" onClick={() => setLimit(limit + STEP)}>{c.showMoreMatches}</button>}
  </section>;
}
