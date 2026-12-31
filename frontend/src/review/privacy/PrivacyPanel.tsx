import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { CircleAlert, LoaderCircle, Plus, Search, X } from "lucide-react";
import { baseName } from "../../batch/logic";
import { localizeError, type Language } from "../../i18n";
import type { ReviewPanelProps } from "../panels";
import { usePlan } from "../usePlan";
import { fill, privacyCopy, type PrivacyCopy } from "./copy";
import { chosenState, groupFindings, isChosen, pageList, type Category, type FilePlan, type Finding, type PrivacyPlan, type ValueGroup } from "./findings";
import PagePicture from "./PagePicture";
import "./privacy.css";

const FIRST_VALUES = 60;

type Focus = { file: string; finding: Finding };
type Actions = { changes: ReadonlyMap<string, boolean>; focused: string; copy: PrivacyCopy; tick: (items: Finding[], chosen: boolean) => void; look: (finding: Finding) => void };

function categoryName(category: Category, copy: PrivacyCopy): string {
  return category === "unread" ? copy.unreadCategory : copy[category];
}

function placeName(finding: Finding, copy: PrivacyCopy): string {
  const kind = { text: "", picture: "", scan: copy.scan, field: copy.field, note: copy.note, link: copy.link, document: copy.ofDocument }[finding.place];
  return [finding.page === null ? "" : fill(copy.page, { n: finding.page }), kind].filter(Boolean).join(" · ");
}

function Tick({ items, label, actions }: { items: Finding[]; label: string; actions: Actions }) {
  const box = useRef<HTMLInputElement>(null);
  const state = chosenState(items, actions.changes);
  useEffect(() => { if (box.current) box.current.indeterminate = state === "some"; }, [state]);
  return <input ref={box} type="checkbox" aria-label={label} checked={state === "all"} onChange={() => actions.tick(items, state !== "all")} />;
}

function Context({ finding }: { finding: Finding }) {
  if (!finding.before.trim() && !finding.after.trim()) return null;
  return <span className="privacy-context">{finding.before && "…"}{finding.before}<mark>{finding.text}</mark>{finding.after}{finding.after && "…"}</span>;
}

function ValueRow({ value, actions }: { value: ValueGroup; actions: Actions }) {
  const { copy } = actions;
  const first = value.items[0];
  const name = first.text || copy.unreadItem;
  const place = placeName(first, copy);
  return <li className={value.items.some((item) => item.id === actions.focused) ? "is-focused" : undefined}>
    <div className="privacy-value">
      <Tick items={value.items} label={`${name} · ${place}`} actions={actions} />
      <button type="button" className="privacy-look" onClick={() => actions.look(first)}>
        <span className="privacy-value-name"><strong>{name}</strong>{!value.sure && value.category !== "unread" && <em>{copy.possible}</em>}</span>
        <small>{value.items.length > 1 ? fill(copy.places, { n: value.items.length }) : place}</small>
        <Context finding={first} />
      </button>
    </div>
    {value.items.length > 1 && <details>
      <summary>{copy.showPlaces}</summary>
      <ul>{value.items.slice(0, 200).map((item) => <li key={item.id} className="privacy-value">
        <Tick items={[item]} label={`${name} · ${placeName(item, copy)}`} actions={actions} />
        <button type="button" className="privacy-look" onClick={() => actions.look(item)}><small>{placeName(item, copy)}</small><Context finding={item} /></button>
      </li>)}</ul>
    </details>}
  </li>;
}

function CategoryList({ category, values, actions }: { category: Category; values: ValueGroup[]; actions: Actions }) {
  const { copy, changes } = actions;
  const [limit, setLimit] = useState(FIRST_VALUES);
  const items = useMemo(() => values.flatMap((value) => value.items), [values]);
  const name = categoryName(category, copy);
  const ticked = values.filter((value) => chosenState(value.items, changes) !== "none").length;
  return <section className="privacy-category" aria-label={name}>
    <label className="privacy-category-heading"><Tick items={items} label={fill(copy.all, { name })} actions={actions} /><strong>{name}</strong><small>{ticked} / {values.length}</small></label>
    <ul>{values.slice(0, limit).map((value) => <ValueRow key={value.key} value={value} actions={actions} />)}</ul>
    {values.length > limit && <button type="button" className="secondary-button" onClick={() => setLimit(limit + 200)}>{copy.more} ({values.length - limit})</button>}
  </section>;
}

function FileNotices({ file, copy }: { file: FilePlan; copy: PrivacyCopy }) {
  const notices = [
    file.unread_pages?.length ? `${fill(copy.unread, { pages: pageList(file.unread_pages) })}${file.unread_reason === "unavailable" ? ` ${copy.unavailable}` : ""}` : "",
    file.unclear_pages?.length ? fill(copy.unclear, { pages: pageList(file.unclear_pages) }) : "",
    file.scanned_pages?.length ? fill(copy.scanned, { pages: pageList(file.scanned_pages) }) : "",
    file.attachments ? copy.attachments : "", file.hidden_layers ? copy.layers : "", file.signatures ? copy.signatures : "",
  ].filter(Boolean);
  if (!notices.length) return null;
  return <ul className="privacy-notices">{notices.map((notice) => <li key={notice}><CircleAlert size={15} aria-hidden="true" />{notice}</li>)}</ul>;
}

function FileSection({ file, titled, actions, language }: { file: FilePlan; titled: boolean; actions: Actions; language: Language }) {
  const { copy } = actions;
  const categories = useMemo(() => groupFindings(file.findings), [file]);
  return <section className="privacy-file" aria-label={baseName(file.input)}>
    {titled && <h3 title={file.input}>{baseName(file.input)}</h3>}
    {file.error
      ? <p className="privacy-error"><strong>{copy.failed}.</strong> {localizeError(file.error, language)}</p>
      : <><FileNotices file={file} copy={copy} />{categories.length === 0 && <p className="privacy-nothing">{copy.nothing}</p>}</>}
    {categories.map(({ category, values }) => <CategoryList key={category} category={category} values={values} actions={actions} />)}
  </section>;
}

/** Shows what was found and lets the person decide, place by place, what will be hidden. */
export default function PrivacyPanel({ files, parameters, language, onParameters, onReady }: ReviewPanelProps) {
  const copy = privacyCopy(language);
  const [words, setWords] = useState<string[]>(() => Array.isArray(parameters.private_words) ? parameters.private_words.map(String) : []);
  const [draft, setDraft] = useState("");
  const [changes, setChanges] = useState<ReadonlyMap<string, boolean>>(new Map());
  const [focus, setFocus] = useState<Focus | null>(null);
  const { plan, running, progress, error, start, cancel } = usePlan<PrivacyPlan>("redact_personal_data", files, words.join("\n"));

  // `start` changes with the files and the words, and each change needs another search.
  const search = useRef(() => {});
  search.current = () => { void start({ private_words: words }); };
  useEffect(() => { search.current(); }, [start]);

  const chosen = useMemo(() => (plan?.files ?? []).flatMap((file) => file.findings.filter((finding) => isChosen(finding, changes)).map((finding) => ({ id: finding.id, value: `${file.input}\n${finding.group}` }))), [plan, changes]);
  const report = useRef({ onParameters, onReady });
  report.current = { onParameters, onReady };
  useEffect(() => {
    // The identifiers do not say what they hide, so they can stay in the history. The words are kept only in memory.
    report.current.onParameters({ confirm: chosen.map((item) => item.id), private_words: words, same_value: false });
    report.current.onReady(chosen.length > 0);
  }, [chosen, words]);
  useEffect(() => () => report.current.onReady(false), []);

  useEffect(() => {
    // Opens the first item of the list that is on a page.
    for (const file of plan?.files ?? []) {
      const finding = groupFindings(file.findings).flatMap(({ values }) => values.flatMap((value) => value.items)).find((item) => item.page !== null);
      if (finding) { setFocus({ file: file.input, finding }); return; }
    }
    setFocus(null);
  }, [plan]);

  const addWords = (event: FormEvent) => {
    event.preventDefault();
    const added = draft.split(/[\n;]/).map((word) => word.trim()).filter(Boolean);
    if (added.length) setWords([...new Set([...words, ...added])]);
    setDraft("");
  };
  const tick = (items: Finding[], value: boolean) => setChanges((current) => {
    const next = new Map(current);
    items.forEach((item) => next.set(item.id, value));
    return next;
  });
  const analysed = plan?.files.filter((file) => !file.error) ?? [];
  const missing = (index: number) => analysed.length > 0 && analysed.every((file) => file.missing_words?.includes(index));
  const hasPossible = analysed.some((file) => file.findings.some((finding) => finding.confidence === "possible"));
  const untouched = analysed.length > 1 && chosen.length > 0 && analysed.some((file) => !file.findings.some((finding) => isChosen(finding, changes)));
  const focusFile = focus && plan?.files.find((file) => file.input === focus.file);

  return <section className="privacy-panel">
    <form className="privacy-words" onSubmit={addWords}>
      <label htmlFor="privacy-word">{copy.wordsLabel}</label>
      <div><input id="privacy-word" value={draft} placeholder={copy.wordsPlaceholder} autoComplete="off" aria-describedby="privacy-word-hint" onChange={(event) => setDraft(event.target.value)} />
        <button type="submit" className="secondary-button" disabled={!draft.trim()}><Plus size={15} aria-hidden="true" />{copy.add}</button></div>
      <small id="privacy-word-hint">{copy.wordsHint}</small>
      {words.length > 0 && <ul>{words.map((word, index) => <li key={word}><span>{word}{missing(index) && <small> · {copy.notFound}</small>}</span><button type="button" aria-label={fill(copy.remove, { word })} onClick={() => setWords(words.filter((entry) => entry !== word))}><X size={13} aria-hidden="true" /></button></li>)}</ul>}
    </form>

    {running && <div className="privacy-searching" role="status">
      <LoaderCircle size={17} className="spin" aria-hidden="true" /><span>{copy.searching}</span>
      <progress max={100} value={progress} aria-label={copy.searching} />
      <button type="button" className="secondary-button" onClick={cancel}>{copy.cancel}</button>
    </div>}
    {error !== null && <p className="privacy-error" role="alert">{localizeError(error, language) || copy.failed}</p>}
    {!running && !plan && <button type="button" className="primary-button" disabled={files.length === 0} onClick={() => search.current()}><Search size={16} aria-hidden="true" />{copy.search}</button>}

    {plan && <>
      <div className="privacy-total" role="status">
        <strong>{chosen.length ? fill(copy.total, { values: new Set(chosen.map((item) => item.value)).size, places: chosen.length }) : copy.chooseOne}</strong>
        {hasPossible && <small>{copy.possibleHint}</small>}
        {untouched && <small>{copy.noCopy}</small>}
      </div>
      <div className="privacy-columns">
        <div className="privacy-list">
          {plan.files.map((file) => <FileSection key={file.input} file={file} titled={plan.files.length > 1} language={language}
            actions={{ changes, focused: focus?.finding.id ?? "", copy, tick, look: (finding) => setFocus({ file: file.input, finding }) }} />)}
        </div>
        <aside className="privacy-page" aria-label={copy.preview}>
          {focus && focusFile && focus.finding.page !== null
            ? <><p><strong>{fill(copy.page, { n: focus.finding.page })}</strong>{plan.files.length > 1 && ` · ${baseName(focus.file)}`}<small>{copy.previewHint}</small></p>
              <PagePicture file={focus.file} page={focus.finding.page} findings={focusFile.findings} focused={focus.finding.id} changes={changes} language={language} /></>
            : <p className="privacy-picture-status">{focus ? copy.ofDocument : copy.previewEmpty}</p>}
        </aside>
      </div>
    </>}
  </section>;
}
