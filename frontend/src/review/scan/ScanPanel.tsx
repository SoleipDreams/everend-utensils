import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, CircleAlert, LoaderCircle, RotateCcw, RotateCw, Scan } from "lucide-react";
import { baseName } from "../../batch/logic";
import DocumentParameter from "../../batch/DocumentParameter";
import { requestBridge } from "../../bridge";
import { localizeError } from "../../i18n";
import type { ReviewPanelProps } from "../panels";
import { usePlan } from "../usePlan";
import CornerEditor from "./CornerEditor";
import { scanCopy } from "./copy";
import { FULL, isFull, mergeOrder, scanParameters, settle, signature, type Correction, type PlannedPhoto, type ScanMode, type ScanPlan } from "./logic";
import "./scan.css";

const MODES: ScanMode[] = ["auto", "color", "bw", "photo"];
const REFRESH_DELAY = 450;
type Picture = { data_uri: string; width: number; height: number };

export default function ScanPanel({ files, parameters, language, onParameters, onReady }: ReviewPanelProps) {
  const copy = scanCopy(language);
  const [general, setGeneral] = useState<ScanMode>("auto");
  const [order, setOrder] = useState(files);
  const [corrections, setCorrections] = useState<Record<string, Correction>>({});
  const [analysis, setAnalysis] = useState<{ key: string; photos: Record<string, PlannedPhoto>; text: ScanPlan["text"] | null }>({ key: "", photos: {}, text: null });
  const [views, setViews] = useState<Record<string, { signature: string; after: string }>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const [picture, setPicture] = useState<{ path: string; image: Picture | null; error?: string } | null>(null);
  const [stopped, setStopped] = useState(false);

  const recognize = parameters.recognize_text !== false;
  const ocrLanguage = String(parameters.ocr_language ?? "auto");
  const key = `${recognize}|${ocrLanguage}`;
  const photos = analysis.key === key ? analysis.photos : {};
  const list = files.join("\n");
  const missing = useMemo(() => files.filter((path) => !photos[path]).sort(), [list, analysis, key]);

  // Only the photos that are new are analysed; changing the order or a correction does not start again.
  const plan = usePlan<ScanPlan>("scan_photos", missing, key);
  const { start } = plan;
  useEffect(() => {
    if (missing.length && !stopped) void start({ recognize_text: recognize, ocr_language: ocrLanguage });
  }, [start, stopped]);
  useEffect(() => {
    if (!plan.plan) return;
    const found = Object.fromEntries(plan.plan.photos.map((photo) => [photo.file, photo]));
    // A photo without an answer would be asked for again and again.
    for (const path of missing) found[path] ??= { file: path, name: baseName(path), error: copy.failed } as PlannedPhoto;
    const text = plan.plan.text;
    setAnalysis((current) => ({ key, photos: { ...(current.key === key ? current.photos : {}), ...found }, text }));
    setViews((current) => ({ ...current, ...Object.fromEntries(Object.values(found).filter((photo) => !photo.error).map((photo) => [photo.file, { signature: signature(photo), after: photo.after ?? "" }])) }));
  }, [plan.plan]);

  useEffect(() => {
    setOrder((current) => mergeOrder(current, files));
    setStopped(false);
    setSelected((current) => current && files.includes(current) ? current : null);
  }, [list]);

  const shown = mergeOrder(order, files).length === order.length && order.every((path) => files.includes(path)) ? order : mergeOrder(order, files);
  const settled = (path: string) => settle(photos[path], corrections[path], general);
  const usable = shown.filter((path) => photos[path] && !photos[path].error && !corrections[path]?.exclude);

  // Previews of what changed since they were drawn.
  const stale = usable.filter((path) => views[path]?.signature !== signature(settled(path)));
  const staleKey = stale.map((path) => signature(settled(path))).join("\n");
  const refresh = usePlan<ScanPlan>("scan_photos", stale, staleKey);
  const { start: startRefresh } = refresh;
  useEffect(() => {
    if (!stale.length || plan.running) return;
    const timer = window.setTimeout(() => void startRefresh({ recognize_text: false, photos: stale.map((file) => ({ file, ...settled(file) })) }), REFRESH_DELAY);
    return () => window.clearTimeout(timer);
  }, [startRefresh, plan.running]);
  useEffect(() => {
    if (!refresh.plan) return;
    const drawn = refresh.plan.photos;
    // Even if one could not be drawn, it counts as up to date: the previous image stays and it is not asked for again.
    setViews((current) => ({ ...current, ...Object.fromEntries(drawn.map((photo) => [photo.file, { signature: signature(settled(photo.file)), after: photo.after ?? current[photo.file]?.after ?? "" }])) }));
  }, [refresh.plan]);

  const complete = !missing.length && files.length > 0;
  useEffect(() => {
    onParameters({
      scan_mode: general, page_size: parameters.page_size ?? "auto", one_per_photo: parameters.one_per_photo === true, two_sided: parameters.two_sided === true,
      recognize_text: recognize, ocr_language: ocrLanguage, ...scanParameters(files, shown, photos, corrections, general),
    });
  }, [general, corrections, analysis, key, shown.join("\n"), list]);
  useEffect(() => { onReady(complete && usable.length > 0); }, [complete, usable.length]);
  useEffect(() => () => onReady(false), []);

  useEffect(() => {
    if (!selected) { setPicture(null); return; }
    let active = true;
    setPicture({ path: selected, image: null });
    requestBridge("preview_image", { input_file: selected })
      .then((response) => { if (!response.ok || !response.preview) throw new Error(String(response.reason || copy.failed)); if (active) setPicture({ path: selected, image: response.preview as Picture }); })
      .catch((reason) => { if (active) setPicture({ path: selected, image: null, error: reason instanceof Error ? reason.message : String(reason) }); });
    return () => { active = false; };
  }, [selected]);

  const correct = (path: string, change: Correction) => setCorrections((current) => ({ ...current, [path]: { ...current[path], ...change } }));
  const move = (index: number, by: -1 | 1) => {
    const next = [...shown];
    if (index + by < 0 || index + by >= next.length) return;
    [next[index], next[index + by]] = [next[index + by], next[index]];
    setOrder(next);
  };
  const turn = (path: string) => correct(path, { rotation: (settled(path).rotation + 90) % 360 });
  const doubtful = (path: string) => photos[path].needs_review && !corrections[path]?.corners && settled(path).mode !== "photo";
  const modeSelect = (value: ScanMode, onChange: (mode: ScanMode) => void) => <select value={value} onChange={(event) => onChange(event.target.value as ScanMode)}>
    {MODES.map((mode) => <option key={mode} value={mode}>{copy.modes[mode]}</option>)}
  </select>;
  const check = (name: "one_per_photo" | "two_sided" | "recognize_text", checked: boolean, label: string, hint?: string) => <label className="batch-check">
    <input type="checkbox" checked={checked} onChange={(event) => onParameters({ [name]: event.target.checked })} /><span><strong>{label}</strong>{hint && <small>{hint}</small>}</span>
  </label>;

  const current = selected && photos[selected] && !photos[selected].error ? selected : null;
  const review = usable.filter(doubtful).length;
  const textMissing = recognize && analysis.key === key && analysis.text && !analysis.text.available;

  return <div className="scan-review">
    <div className="config-form">
      <label className="batch-field"><span>{copy.modeForAll}</span>{modeSelect(general, (mode) => {
        setGeneral(mode);
        setCorrections((all) => Object.fromEntries(Object.entries(all).map(([path, { mode: _own, ...rest }]) => [path, rest])));
      })}</label>
      <label className="batch-field"><span>{copy.pageSize}</span><select value={String(parameters.page_size ?? "auto")} onChange={(event) => onParameters({ page_size: event.target.value })}>
        <option value="auto">{copy.sizeAuto}</option><option value="a4">A4</option><option value="letter">{copy.sizeLetter}</option>
      </select></label>
      {check("one_per_photo", parameters.one_per_photo === true, copy.onePerPhoto)}
      {check("two_sided", parameters.two_sided === true, copy.twoSided, copy.twoSidedHint)}
      {check("recognize_text", recognize, copy.recognize, copy.recognizeHint)}
      {recognize && <DocumentParameter name="ocr_language" operation="scan_photos" value={ocrLanguage} language={language} onChange={(value) => onParameters({ ocr_language: value })} />}
    </div>

    {textMissing && <p className="scan-note" role="status"><CircleAlert size={15} aria-hidden="true" /><span>{copy.noText}<small>{localizeError(analysis.text?.reason ?? "", language)}</small></span></p>}
    {plan.running && <div className="scan-note" role="status"><LoaderCircle size={15} className="spin" aria-hidden="true" /><span>{copy.looking} {plan.progress} %</span><button type="button" className="secondary-button" onClick={() => { setStopped(true); plan.cancel(); }}>{copy.stop}</button></div>}
    {!plan.running && (plan.error || (stopped && missing.length > 0)) && <div className="scan-note scan-problem" role="alert"><CircleAlert size={15} aria-hidden="true" /><span>{plan.error ? localizeError(plan.error, language) : copy.stopped}</span><button type="button" className="secondary-button" onClick={() => { if (stopped) setStopped(false); else void start({ recognize_text: recognize, ocr_language: ocrLanguage }); }}><RotateCcw size={14} aria-hidden="true" />{copy.again}</button></div>}
    {complete && <p className={`scan-note${review ? " scan-doubt" : ""}`} role="status">{review > 0 && <CircleAlert size={15} aria-hidden="true" />}<span>{review ? copy.review(review) : copy.allGood}</span></p>}

    <ol className="scan-photos" aria-label={copy.photos}>
      {shown.map((path, index) => {
        const photo = photos[path], name = baseName(path);
        if (!photo) return <li key={path} className="scan-photo"><span className="scan-thumbnail"><LoaderCircle size={18} className="spin" aria-hidden="true" /></span><span className="scan-name" title={path}>{index + 1}. {name}</span></li>;
        const excluded = corrections[path]?.exclude === true;
        return <li key={path} className={`scan-photo${excluded || photo.error ? " scan-excluded" : ""}${path === current ? " scan-selected" : ""}`}>
          {photo.error
            ? <span className="scan-thumbnail scan-error"><CircleAlert size={18} aria-hidden="true" /><small>{/\.hei[cf]$/i.test(path) ? copy.heic : localizeError(photo.error, language)}</small></span>
            : <button type="button" className="scan-thumbnail" aria-pressed={path === current} aria-label={copy.edit(name)} onClick={() => setSelected(path === current ? null : path)}>
              {views[path]?.after && <img src={views[path].after} alt="" />}
              {stale.includes(path) && <LoaderCircle size={18} className="spin scan-refreshing" aria-hidden="true" />}
              {!excluded && doubtful(path) && <span className="scan-badge"><CircleAlert size={12} aria-hidden="true" />{copy.check}</span>}
            </button>}
          <span className="scan-name" title={path}>{index + 1}. {name}</span>
          {photo.only_first_image && <small>{copy.firstOnly}</small>}
          {photo.error ? <small>{copy.leftOut}</small> : <label className="scan-include"><input type="checkbox" checked={!excluded} aria-label={copy.include(name)} onChange={(event) => correct(path, { exclude: !event.target.checked })} />{copy.included}</label>}
          <span className="scan-actions">
            <button type="button" aria-label={copy.earlier(name)} title={copy.earlier(name)} aria-disabled={index === 0} onClick={() => move(index, -1)}><ArrowLeft size={14} /></button>
            <button type="button" aria-label={copy.later(name)} title={copy.later(name)} aria-disabled={index === shown.length - 1} onClick={() => move(index, 1)}><ArrowRight size={14} /></button>
            {!photo.error && <button type="button" aria-label={copy.turn(name)} title={copy.turn(name)} onClick={() => turn(path)}><RotateCw size={14} /></button>}
          </span>
        </li>;
      })}
    </ol>

    {current && <section className="scan-editor" aria-label={copy.edit(baseName(current))}>
      <div className="scan-editor-heading"><strong>{baseName(current)}</strong><button type="button" className="secondary-button" onClick={() => setSelected(null)}>{copy.close}</button></div>
      {doubtful(current) && <p className="scan-note scan-doubt"><CircleAlert size={15} aria-hidden="true" /><span>{photos[current].found ? copy.unsure : copy.noEdges}</span></p>}
      <div className="scan-compare">
        <figure><figcaption>{copy.original}</figcaption>
          {picture?.image ? <CornerEditor picture={picture.image.data_uri} width={picture.image.width} height={picture.image.height} corners={settled(current).corners} copy={copy} onChange={(corners) => correct(current, { corners })} />
            : picture?.error ? <p className="scan-problem" role="alert">{localizeError(picture.error, language)}</p> : <LoaderCircle size={18} className="spin" aria-hidden="true" />}
        </figure>
        <figure aria-busy={stale.includes(current)}><figcaption>{copy.result}</figcaption>{views[current]?.after && <img className={stale.includes(current) ? "scan-old" : ""} src={views[current].after} alt={copy.result} />}</figure>
      </div>
      <p className="scan-hint" id="scan-corner-hint">{copy.cornerHint}</p>
      <div className="scan-tools">
        <label><span>{copy.modeForThis}</span>{modeSelect(corrections[current]?.mode ?? general, (mode) => correct(current, { mode }))}</label>
        <button type="button" className="secondary-button" onClick={() => turn(current)}><RotateCw size={14} aria-hidden="true" />{copy.turnThis}</button>
        <button type="button" className="secondary-button" disabled={isFull(settled(current).corners)} onClick={() => correct(current, { corners: FULL })}><Scan size={14} aria-hidden="true" />{copy.wholePhoto}</button>
        <button type="button" className="secondary-button" disabled={!corrections[current]} onClick={() => setCorrections(({ [current]: _own, ...rest }) => rest)}><RotateCcw size={14} aria-hidden="true" />{copy.undo}</button>
      </div>
    </section>}
    {refresh.error && <p className="scan-note scan-problem" role="alert"><CircleAlert size={15} aria-hidden="true" /><span>{localizeError(refresh.error, language)}</span></p>}
  </div>;
}
