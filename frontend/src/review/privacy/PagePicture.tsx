import { useEffect, useRef, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { requestBridge } from "../../bridge";
import type { Language } from "../../i18n";
import { fill, privacyCopy } from "./copy";
import { isChosen, type Finding } from "./findings";

const REMEMBERED = 12;

/** A page of the original with a mark on each finding, to judge them where they are. */
export default function PagePicture({ file, page, findings, focused, changes, language }: {
  file: string; page: number; findings: Finding[]; focused: string; changes: ReadonlyMap<string, boolean>; language: Language;
}) {
  const copy = privacyCopy(language);
  const [picture, setPicture] = useState<{ key: string; source: string | null } | null>(null);
  const remembered = useRef(new Map<string, string>());
  const focusedMark = useRef<HTMLSpanElement>(null);
  const key = `${page}\n${file}`;

  useEffect(() => {
    const known = remembered.current.get(key);
    if (known) { setPicture({ key, source: known }); return undefined; }
    let current = true;
    const id = `source-${page - 1}`;
    requestBridge("preview_pdf_page", { input_file: file, page_id: id, scale: 1.6, manifest: { schema_version: 1, pages: [{ id, kind: "source", source_index: page - 1 }] } })
      .then((response) => {
        const preview = response.preview as unknown as { mime: string; data: string } | undefined;
        const source = response.ok && preview ? `data:${preview.mime};base64,${preview.data}` : null;
        if (source) {
          remembered.current.set(key, source);
          if (remembered.current.size > REMEMBERED) remembered.current.delete(remembered.current.keys().next().value as string);
        }
        if (current) setPicture({ key, source });
      })
      .catch(() => { if (current) setPicture({ key, source: null }); });
    return () => { current = false; };
  }, [file, key, page]);

  const shown = picture?.key === key ? picture : null;
  useEffect(() => { focusedMark.current?.scrollIntoView?.({ block: "nearest" }); }, [focused, shown]);

  if (!shown) return <p className="privacy-picture-status" role="status"><LoaderCircle size={16} className="spin" aria-hidden="true" />{copy.loading}</p>;
  if (!shown.source) return <p className="privacy-picture-status" role="status">{copy.previewError}</p>;
  return <div className="privacy-picture"><div>
    <img src={shown.source} alt={fill(copy.page, { n: page })} draggable={false} />
    {findings.filter((finding) => finding.page === page).flatMap((finding) => finding.areas.map(([left, top, width, height], index) => <span
      key={`${finding.id}-${index}`}
      ref={finding.id === focused && index === 0 ? focusedMark : undefined}
      className={`privacy-mark${isChosen(finding, changes) ? " is-chosen" : ""}${finding.id === focused ? " is-focused" : ""}`}
      style={{ left: `${left * 100}%`, top: `${top * 100}%`, width: `${width * 100}%`, height: `${height * 100}%` }}
      aria-hidden="true"
    />))}
  </div></div>;
}
