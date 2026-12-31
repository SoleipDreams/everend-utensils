import type { Language } from "../i18n";
import type { Comparison } from "../types";
import { renameCopy } from "../review/rename/copy";
import { signatureCopy } from "../signatures/copy";
import { documentCopy } from "./documentTools";

export function emptyResultText(operation: string, language: Language): string | null {
  const copy = documentCopy(language);
  return operation === "ocr_pdf" ? copy.noScans : operation === "pdf_tables_to_excel" ? copy.noTables : operation === "rename_by_content" ? renameCopy(language).notSkipped : operation === "review_signatures" ? signatureCopy(language).reviewedOnly : null;
}

/** What changed between two documents, in plain words. The marked PDF has the detail. */
export default function DocumentSummary({ comparison, language }: { comparison: Comparison; language: Language }) {
  const copy = documentCopy(language);
  if (comparison.identical) return <p className="document-summary" role="status"><strong>{copy.identical}</strong></p>;
  const rows: Array<[string, string | number]> = [
    [copy.modified, comparison.modified], [copy.added, comparison.added], [copy.removed, comparison.removed], [copy.visual, comparison.visual_pages],
    [copy.addedPages, comparison.added_pages.join(", ")], [copy.removedPages, comparison.removed_pages.join(", ")],
  ];
  return <section className="document-summary" role="status">
    <strong>{copy.differences}</strong>
    <dl>{rows.filter(([, amount]) => amount).map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{amount}</dd></div>)}</dl>
  </section>;
}
