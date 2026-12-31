import type { PdfPageDescriptor } from "./types";

export type PdfTextSpan = NonNullable<PdfPageDescriptor["text_blocks"]>[number];

/** Position along the direction of the text and across it. Both are the page axes unless the text is turned. */
function along(part: PdfTextSpan) {
  const [x, y] = part.origin || [part.bounds.x, part.bounds.y + part.bounds.height * 0.8];
  if (!part.rotation) return { start: part.bounds.x, baseline: y };
  const angle = part.rotation * Math.PI / 180;
  return { start: x * Math.cos(angle) + y * Math.sin(angle), baseline: y * Math.cos(angle) - x * Math.sin(angle) };
}

/** Order fragments by their visual baseline, then by horizontal position. */
export function groupTextLines(parts: PdfTextSpan[]): PdfTextSpan[][] {
  const lines: Array<{ baseline: number; size: number; spans: PdfTextSpan[] }> = [];
  const scripts = parts.filter((part) => part.script);
  for (const part of scripts.length < parts.length ? parts.filter((part) => !part.script) : parts) {
    const baseline = along(part).baseline;
    const size = part.size || part.bounds.height || 10;
    const line = lines.find((candidate) => Math.abs(candidate.baseline - baseline) <= Math.min(candidate.size, size) * 0.35);
    if (line) line.spans.push(part);
    else lines.push({ baseline, size, spans: [part] });
  }
  // A superscript has its own baseline, but it is read with the line that it is raised from.
  if (scripts.length < parts.length) for (const part of scripts) {
    const baseline = along(part).baseline;
    const distance = (line: { baseline: number }) => Math.abs(line.baseline - baseline);
    const line = lines.reduce((nearest, candidate) => distance(candidate) < distance(nearest) ? candidate : nearest);
    if (distance(line) <= line.size) line.spans.push(part);
    else lines.push({ baseline, size: part.size, spans: [part] });
  }
  lines.sort((left, right) => left.baseline - right.baseline);
  return lines.map((line) => line.spans.sort((left, right) => along(left).start - along(right).start));
}

export function paragraphAlignment(parts: NonNullable<PdfPageDescriptor["text_blocks"]>): "left" | "center" | "right" | "justify" {
  if (parts[0]?.alignment) return parts[0].alignment;
  const lines = groupTextLines(parts).map((line) => ({
    left: Math.min(...line.map((part) => part.bounds.x)),
    right: Math.max(...line.map((part) => part.bounds.x + part.bounds.width)),
    size: Math.max(...line.map((part) => part.size)),
  }));
  if (lines.length < 3) return "left";
  const left = Math.min(...lines.map((line) => line.left));
  const right = Math.max(...lines.map((line) => line.right));
  const width = right - left;
  const preceding = lines.slice(0, -1);
  const filled = preceding.filter((line) => Math.abs(line.left - left) < line.size * 1.5 && right - line.right < width * 0.05).length;
  return width > 0 && filled >= Math.ceil(preceding.length * 0.7) && right - lines[lines.length - 1].right > width * 0.025 ? "justify" : "left";
}

