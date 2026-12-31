import type { Language } from "../../i18n";
import { noticeText, seriesCopy } from "./copy";
import "../review.css";

export type SeriesDetails = { notices?: Array<{ code: string; rows: number[] }>; items?: Array<{ row?: number; code?: string; status: string }> };

const rowsText = (rows: number[]) => rows.slice(0, 20).join(", ") + (rows.length > 20 ? "…" : "");

/** Rows of the table that need a look, or that could not be turned into a document. */
export default function SeriesResult({ details, language }: { details: SeriesDetails; language: Language }) {
  if (!details.notices) return null;
  const copy = seriesCopy(language);
  const texts = new Map<string, number[]>();
  for (const { code, rows } of details.notices) texts.set(noticeText(code, copy), [...new Set([...(texts.get(noticeText(code, copy)) ?? []), ...rows])].sort((a, b) => a - b));
  const failed = (details.items ?? []).filter((item) => item.status === "failed");
  if (!texts.size && !failed.length) return null;
  return <section className="document-summary review-panel" role="status">
    {failed.length > 0 && <div><strong>{copy.failedRows}</strong><ul className="review-list">{failed.map((item) => <li key={item.row}>{copy.row} {item.row}: {noticeText(item.code ?? "failed", copy)}</li>)}</ul></div>}
    {texts.size > 0 && <div><strong>{copy.checkRows}</strong><ul className="review-list">{[...texts].map(([text, rows]) => <li key={text}>{text}: {copy.row} {rowsText(rows)}</li>)}</ul></div>}
  </section>;
}
