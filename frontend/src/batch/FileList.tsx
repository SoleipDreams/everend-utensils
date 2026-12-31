import { useEffect, useRef } from "react";
import { ArrowDown, ArrowDownAZ, ArrowUp, FileText, FolderPlus, Plus, X } from "lucide-react";
import type { Language } from "../i18n";
import type { FileEntry } from "../types";
import { batchCopy } from "./copy";
import { formatBytes, movePath, repeatedFolders, sortPaths } from "./logic";

type Props = {
  files: FileEntry[];
  language: Language;
  reorderable?: boolean;
  canAdd?: boolean;
  disabled?: boolean;
  onChange: (paths: string[]) => void;
  onAddFiles: () => void;
  onAddFolder: () => void;
};

export default function FileList({ files, language, reorderable = false, canAdd = true, disabled = false, onChange, onAddFiles, onAddFolder }: Props) {
  const copy = batchCopy(language);
  const listRef = useRef<HTMLOListElement>(null);
  const focusAfterRemoval = useRef<number | null>(null);
  const paths = files.map((file) => file.path);
  const folders = repeatedFolders(paths);
  const totalSize = files.reduce((sum, file) => sum + (file.size_bytes ?? 0), 0);

  useEffect(() => {
    if (focusAfterRemoval.current === null) return;
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>(".batch-file-remove");
    buttons?.[Math.min(focusAfterRemoval.current, buttons.length - 1)]?.focus();
    focusAfterRemoval.current = null;
  }, [files]);

  function remove(index: number) {
    focusAfterRemoval.current = index;
    onChange(paths.filter((_, position) => position !== index));
  }

  return (
    <section className="batch-files" aria-label={copy.listLabel}>
      <div className="batch-files-toolbar">
        <strong aria-live="polite">{copy.files(files.length)}{totalSize > 0 && ` · ${formatBytes(totalSize)}`}</strong>
        <div>
          {reorderable && files.length > 1 && <button type="button" onClick={() => onChange(sortPaths(paths))} disabled={disabled}><ArrowDownAZ size={14} />{copy.sort}</button>}
          {canAdd && <button type="button" onClick={onAddFiles} disabled={disabled}><Plus size={14} />{copy.addFiles}</button>}
          {canAdd && <button type="button" onClick={onAddFolder} disabled={disabled}><FolderPlus size={14} />{copy.addFolder}</button>}
          {files.length > 1 && <button type="button" onClick={() => onChange([])} disabled={disabled}><X size={14} />{copy.clear}</button>}
        </div>
      </div>
      <ol className="batch-file-list" ref={listRef}>
        {files.map((file, index) => (
          <li key={file.path}>
            {reorderable ? <span className="batch-file-position">{index + 1}</span> : <FileText size={15} aria-hidden="true" />}
            <span className="batch-file-name" title={file.path}>{file.name}{folders.get(file.path) && <small> · {folders.get(file.path)}</small>}</span>
            {file.size_bytes !== undefined && <small>{formatBytes(file.size_bytes)}</small>}
            {/* aria-disabled keeps keyboard focus when a file reaches either end. */}
            {reorderable && files.length > 1 && <>
              <button type="button" aria-label={copy.up(file.name)} title={copy.up(file.name)} aria-disabled={index === 0} disabled={disabled} onClick={() => { if (index > 0) onChange(movePath(paths, index, -1)); }}><ArrowUp size={14} /></button>
              <button type="button" aria-label={copy.down(file.name)} title={copy.down(file.name)} aria-disabled={index === files.length - 1} disabled={disabled} onClick={() => { if (index < files.length - 1) onChange(movePath(paths, index, 1)); }}><ArrowDown size={14} /></button>
            </>}
            <button type="button" className="batch-file-remove" aria-label={copy.remove(file.name)} title={copy.remove(file.name)} disabled={disabled} onClick={() => remove(index)}><X size={14} /></button>
          </li>
        ))}
      </ol>
      {canAdd && <p className="batch-files-hint">{copy.dropMore}</p>}
    </section>
  );
}
