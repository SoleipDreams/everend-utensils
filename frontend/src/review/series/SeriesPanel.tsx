import { useEffect, useRef, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { ChevronLeft, ChevronRight, LoaderCircle, Table2 } from "lucide-react";
import type { ReviewPanelProps } from "../panels";
import PatternInput from "../PatternInput";
import { useProposal } from "../useProposal";
import { noticeText, seriesCopy } from "./copy";
import "../review.css";

type Mark = { name: string; kind: "field" | "mark"; pages: number[]; column: string | null; status: "matched" | "missing" | "blank" | "unchanged" | "blocked"; quoted: boolean };
type Coded = { code: string; message: string; fields?: string[] };
export type SeriesPlan = {
  ready: boolean; marks: Mark[]; missing: string[]; columns: string[]; unused_columns: string[]; sheets: string[]; sheet: string | null; documents: number; row_numbers: number[];
  empty_cells: Array<{ row: number; column: string }>; empty_count: number; name_pattern: string; notes: Coded[]; names: Array<{ row: number; name: string }>;
  preview?: { row: number; pictures: Array<{ page: number; width: number; height: number; data_uri: string }>; warnings: Coded[]; error?: Coded };
};

const BLANK = "\0blank", KEEP = "\0keep", CHOOSE = "\0choose";
const EMPTY_SHOWN = 6;
const fileName = (path: string) => path.split(/[\\/]/).pop() || path;

export default function SeriesPanel({ files, parameters, language, onParameters, onReady }: ReviewPanelProps) {
  const copy = seriesCopy(language);
  const table = String(parameters.table || "");
  const matching = (parameters.matching ?? {}) as Record<string, string | null>;
  const [previewRow, setPreviewRow] = useState<number | null>(null);
  const { plan, current, waiting, error } = useProposal<SeriesPlan>("fill_series", files, table ? {
    table, sheet: parameters.sheet, matching, rows: parameters.rows, name_pattern: parameters.name_pattern, ...(previewRow ? { preview_row: previewRow } : {}),
  } : null);

  const ready = current && Boolean(plan?.ready);
  useEffect(() => { onReady(ready); return () => onReady(false); }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps

  // The choices for one template mean nothing in another one.
  const template = useRef(files[0]);
  useEffect(() => {
    if (template.current !== files[0]) onParameters({ matching: undefined, name_pattern: undefined });
    template.current = files[0];
  }, [files[0]]); // eslint-disable-line react-hooks/exhaustive-deps

  async function chooseTable() {
    const chosen = await open({ multiple: false, filters: [{ name: "Excel, CSV", extensions: ["xlsx", "csv"] }] });
    if (typeof chosen !== "string") return;
    setPreviewRow(null);
    onParameters({ table: chosen, sheet: undefined, matching: undefined, rows: undefined, name_pattern: undefined });
  }

  function match(name: string, value: string) {
    if (value === CHOOSE) return;
    onParameters({ matching: { ...matching, [name]: value === BLANK ? "" : value === KEEP ? null : value } });
  }

  const note = (code: string) => plan?.notes.find((item) => item.code === code);
  const preview = plan?.preview;
  const position = plan && preview ? plan.row_numbers.indexOf(preview.row) : -1;
  const previewName = preview && plan?.names.find((item) => item.row === preview.row)?.name;

  return <div className="review-panel">
    <section>
      <h3>{copy.tableTitle}</h3>
      <div className="review-row">
        <button type="button" className="secondary-button" onClick={() => void chooseTable()}><Table2 size={16} aria-hidden="true" />{table ? copy.changeTable : copy.chooseTable}</button>
        {table && <strong title={table}>{fileName(table)}</strong>}
        {plan && plan.sheets.length > 1 && <label className="review-field">{copy.sheet}
          <select value={plan.sheet ?? ""} onChange={(event) => { setPreviewRow(null); onParameters({ sheet: event.target.value, matching: undefined, rows: undefined, name_pattern: undefined }); }}>{plan.sheets.map((sheet) => <option key={sheet}>{sheet}</option>)}</select>
        </label>}
      </div>
      {!table && <p className="review-hint">{copy.tableHint}</p>}
    </section>

    {table && <p className="review-waiting" role="status">{waiting && <><LoaderCircle size={15} className="spin" aria-hidden="true" />{copy.analyzing}</>}</p>}
    {error && <p className="review-message" data-kind="error" role="alert">{error}</p>}

    {plan && (note("no_marks") ? <p className="review-message" data-kind="error" role="alert">{copy.noMarks}</p> : <>
      <section>
        <div><h3>{copy.matchTitle}</h3><p className="review-hint">{copy.matchHint}</p></div>
        <div className="review-scroll"><table className="review-table">
          <thead><tr><th scope="col">{copy.inTemplate}</th><th scope="col">{copy.column}</th></tr></thead>
          <tbody>{plan.marks.map((mark) => <tr key={mark.name}>
            <td><strong>{mark.name}</strong>{mark.kind === "field" && <small>{copy.field}</small>}</td>
            <td>{mark.status === "blocked" ? <small>{copy.blocked}</small> : <>
              <select aria-label={`${copy.column}: ${mark.name}`} aria-invalid={mark.status === "missing"} value={mark.status === "missing" ? CHOOSE : mark.status === "blank" ? BLANK : mark.status === "unchanged" ? KEEP : mark.column ?? ""} onChange={(event) => match(mark.name, event.target.value)}>
                {mark.status === "missing" && <option value={CHOOSE}>{copy.choose}</option>}
                {plan.columns.map((column) => <option key={column} value={column}>{column}</option>)}
                <option value={BLANK}>{copy.blank}</option>
                <option value={KEEP}>{copy.keep}</option>
              </select>
              {mark.quoted && mark.status === "unchanged" && <small>{copy.quoted}</small>}
            </>}</td>
          </tr>)}</tbody>
        </table></div>
        {plan.missing.length > 0 && <p className="review-message" data-kind="error">{copy.missing} {plan.missing.join(", ")}</p>}
        {plan.empty_count > 0 && <p className="review-message">{copy.empty} {plan.empty_cells.slice(0, EMPTY_SHOWN).map((cell) => `${cell.column} (${copy.row} ${cell.row})`).join(", ")}{plan.empty_count > EMPTY_SHOWN && ` ${copy.emptyMore}`}</p>}
        {plan.unused_columns.length > 0 && <p className="review-hint">{copy.unused} {plan.unused_columns.join(", ")}</p>}
        {(["unclosed", "xfa", "signed"] as const).map((code) => note(code) && <p className="review-message" key={code}>{copy[code]}</p>)}
        {note("radio") && <p className="review-message">{copy.radio} {note("radio")!.fields?.join(", ")}</p>}
      </section>

      <section>
        <PatternInput label={copy.nameTitle} insert={copy.insert} value={String(parameters.name_pattern ?? plan.name_pattern)} onChange={(value) => onParameters({ name_pattern: value })}
          pieces={[{ piece: "plantilla", label: copy.template }, { piece: "fila", label: copy.row }, ...plan.columns.filter((column) => !/[{}]/.test(column)).slice(0, 12).map((column) => ({ piece: column, label: column }))]} />
        <label className="review-check"><input type="checkbox" checked={parameters.join === true} onChange={(event) => onParameters({ join: event.target.checked })} /><span>{copy.join}{plan.marks.some((mark) => mark.kind === "field") && <small>{copy.joinHint}</small>}</span></label>
        <label className="review-field">{copy.rows}<input value={String(parameters.rows ?? "")} placeholder={copy.rowsHint} onChange={(event) => { setPreviewRow(null); onParameters({ rows: event.target.value }); }} /></label>
        <p><strong>{copy.documents}: {plan.documents}</strong></p>
      </section>
    </>)}

    {plan && preview && <section aria-label={copy.preview}>
      <div className="review-row">
        <h3>{copy.preview}</h3>
        <button type="button" className="secondary-button" aria-label={copy.previous} disabled={position <= 0} onClick={() => setPreviewRow(plan.row_numbers[position - 1])}><ChevronLeft size={16} aria-hidden="true" /></button>
        <span aria-live="polite">{copy.row} {preview.row}</span>
        <button type="button" className="secondary-button" aria-label={copy.next} disabled={position < 0 || position >= plan.row_numbers.length - 1} onClick={() => setPreviewRow(plan.row_numbers[position + 1])}><ChevronRight size={16} aria-hidden="true" /></button>
      </div>
      {previewName && !parameters.join && <strong>{previewName}</strong>}
      {preview.error && <p className="review-message" data-kind="error">{noticeText(preview.error.code, copy)}</p>}
      {preview.warnings.length > 0 && <p className="review-message">{[...new Set(preview.warnings.map((item) => noticeText(item.code, copy)))].join(". ")}</p>}
      <div className="review-pictures">{preview.pictures.map((picture) => <img key={picture.page} src={picture.data_uri} width={picture.width} height={picture.height} alt={`${copy.preview}. ${copy.page} ${picture.page}`} />)}</div>
    </section>}
  </div>;
}
