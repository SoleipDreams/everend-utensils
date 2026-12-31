import type { BatchItem, FileEntry, Tool } from "../types";

export type BatchMode = "each" | "combine" | "compare" | "single";
export type FileKind = "pdf" | "image" | "audio" | "video" | "other";

export function baseName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

/** Folder of each file whose name is repeated in the list, so that they can be told apart. */
export function repeatedFolders(paths: string[]): Map<string, string> {
  const counts = new Map<string, number>();
  for (const path of paths) counts.set(baseName(path).toLowerCase(), (counts.get(baseName(path).toLowerCase()) ?? 0) + 1);
  return new Map(paths.filter((path) => (counts.get(baseName(path).toLowerCase()) ?? 0) > 1)
    .map((path) => [path, path.split(/[\\/]/).slice(0, -1).pop() ?? ""]));
}

export function extensionOf(path: string): string {
  const name = baseName(path);
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot).toLowerCase();
}

export function batchModeOf(tool: Tool): BatchMode {
  if (tool.batch_mode) return tool.batch_mode;
  if (tool.operation_id === "merge_pdfs" || tool.operation_id === "images_to_pdf") return "combine";
  return tool.max_files === null ? "each" : "single";
}

export function acceptsExtension(tool: Tool, path: string): boolean {
  return tool.extensions.includes(extensionOf(path));
}

export function compatible(tool: Tool, paths: string[]): boolean {
  if (paths.length < tool.min_files) return false;
  if (tool.max_files !== null && paths.length > tool.max_files) return false;
  return paths.every((path) => acceptsExtension(tool, path));
}

/** Adds files after the current ones, without repeating any of them. */
export function mergePaths(current: string[], added: string[]): string[] {
  return Array.from(new Set([...current, ...added].filter(Boolean)));
}

export function movePath(paths: string[], index: number, direction: -1 | 1): string[] {
  const target = index + direction;
  if (index < 0 || index >= paths.length || target < 0 || target >= paths.length) return paths;
  const next = [...paths];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

/** Natural order, so that "page 2" comes before "page 10". */
export function sortPaths(paths: string[]): string[] {
  return [...paths].sort((a, b) => baseName(a).localeCompare(baseName(b), undefined, { numeric: true, sensitivity: "base" }));
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

// Pillow also registers .mpg and .mpeg, so video is checked before images.
const kindTools: Array<[FileKind, string]> = [["video", "convert_video"], ["audio", "audio_to_text"], ["image", "images_to_pdf"]];

export function groupByKind(paths: string[], tools: Tool[]): Array<{ kind: FileKind; paths: string[] }> {
  const groups = new Map<FileKind, string[]>();
  for (const path of paths) {
    const extension = extensionOf(path);
    const kind = extension === ".pdf"
      ? "pdf"
      : kindTools.find(([, id]) => tools.find((tool) => tool.operation_id === id)?.extensions.includes(extension))?.[0] ?? "other";
    groups.set(kind, [...(groups.get(kind) ?? []), path]);
  }
  const order: FileKind[] = ["pdf", "image", "audio", "video", "other"];
  return order.filter((kind) => groups.has(kind)).map((kind) => ({ kind, paths: groups.get(kind) as string[] }));
}

/** Checks lists such as "1-3,5,8-". An empty value is valid because the field is optional. */
export function validPageRanges(value: string): boolean {
  if (!value.trim()) return true;
  return value.split(",").every((part) => {
    const match = /^\s*(\d+)\s*(?:(-)\s*(\d*)\s*)?$/.exec(part);
    if (!match || Number(match[1]) < 1) return false;
    return !match[3] || Number(match[3]) >= Number(match[1]);
  });
}

/** Leaves out optional parameters that the user did not fill in. */
export function cleanParameters(parameters: Record<string, unknown>, files?: string[]): Record<string, unknown> {
  const next = { ...parameters };
  // A retry has only some of the files that were named or left out in the proposal.
  if (files && next.names) next.names = Object.fromEntries(Object.entries(next.names).filter(([path]) => files.includes(path)));
  if (files && Array.isArray(next.skip)) next.skip = next.skip.filter((path) => files.includes(path));
  if (typeof next.page_ranges === "string" && !next.page_ranges.trim()) delete next.page_ranges;
  return next;
}

export function pendingItems(paths: string[]): BatchItem[] {
  return paths.map((input) => ({ input, status: "pending", output_files: [], error: null }));
}

export function applyItemEvent(
  items: BatchItem[],
  event: { index?: number; file?: string; status?: string; output_files?: string[]; error?: string | null },
): BatchItem[] {
  const index = event.index ?? -1;
  if (!items[index] || !event.status) return items;
  return items.map((item, position) => position === index
    ? { input: event.file || item.input, status: event.status as BatchItem["status"], output_files: event.output_files ?? [], error: event.error ?? null }
    : item);
}

export function unfinished(items: BatchItem[]): BatchItem[] {
  return items.filter((item) => item.status !== "completed");
}

export function toEntries(paths: string[], sizes: Record<string, number>): FileEntry[] {
  return paths.map((path) => ({ path, name: baseName(path), size_bytes: sizes[path], extension: extensionOf(path) }));
}
