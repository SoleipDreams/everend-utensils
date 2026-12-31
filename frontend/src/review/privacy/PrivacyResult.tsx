import { CircleAlert } from "lucide-react";
import { baseName } from "../../batch/logic";
import type { Language } from "../../i18n";
import type { BatchItem } from "../../types";
import { fill, privacyCopy, type PrivacyCopy } from "./copy";
import { pageList } from "./findings";
import "./privacy.css";

export type PrivacyDetails = {
  hidden: number;
  scanned_pages?: number[];
  unread_pages?: number[];
  unclear_pages?: number[];
  attachments?: number;
  hidden_layers?: boolean;
  left?: number;
  linked?: boolean;
  lost_neighbours?: number[];
};

function notes(details: PrivacyDetails, copy: PrivacyCopy): string[] {
  if (!details.hidden) return [copy.nothingHidden];
  const { left, linked, lost_neighbours: lost, unread_pages: unread, unclear_pages: unclear, scanned_pages: scanned, attachments, hidden_layers: layers } = details;
  return [
    left ? fill(copy.left, { n: left }) : "", linked ? copy.linked : "", lost?.length ? fill(copy.lost, { pages: pageList(lost) }) : "",
    unread?.length ? fill(copy.unread, { pages: pageList(unread) }) : "", unclear?.length ? fill(copy.unclear, { pages: pageList(unclear) }) : "",
    scanned?.length ? fill(copy.scanned, { pages: pageList(scanned) }) : "", attachments ? copy.attachments : "", layers ? copy.layers : "",
  ].filter(Boolean);
}

/** What was hidden in each file and what the person still has to look at. */
export default function PrivacyResult({ items, language }: { items: BatchItem[]; language: Language }) {
  const copy = privacyCopy(language);
  const reported = items.flatMap((item) => "privacy" in item ? [{ input: item.input, details: item.privacy as PrivacyDetails }] : []);
  if (!reported.length) return null;
  return <section className="document-summary privacy-result" role="status">
    {reported.some((entry) => entry.details.hidden > 0) && <p className="privacy-check"><CircleAlert size={17} aria-hidden="true" /><strong>{copy.check}</strong></p>}
    {reported.map(({ input, details }) => <div key={input}>
      <p>{items.length > 1 && <strong>{baseName(input)} · </strong>}{fill(copy.hidden, { n: details.hidden })}</p>
      <ul>{notes(details, copy).map((note) => <li key={note}>{note}</li>)}</ul>
    </div>)}
  </section>;
}
