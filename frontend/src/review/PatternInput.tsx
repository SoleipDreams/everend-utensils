import { useId } from "react";

/** A file name with pieces such as {date}, which can also be added with a click. */
export default function PatternInput({ label, insert, value, pieces, onChange }: {
  label: string; insert: string; value: string; pieces: Array<{ piece: string; label: string }>; onChange: (value: string) => void;
}) {
  const id = useId();
  return <div className="review-pattern">
    <label htmlFor={id}>{label}</label>
    <input id={id} value={value} spellCheck={false} onChange={(event) => onChange(event.target.value)} />
    <div className="review-pieces" role="group" aria-label={insert}><span>{insert}</span>
      {pieces.map(({ piece, label: name }) => <button type="button" key={piece} onClick={() => onChange(`${value.trimEnd()} {${piece}}`.trimStart())}>{name}</button>)}
    </div>
  </div>;
}
