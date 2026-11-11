import type { PdfPageDescriptor } from "./types";

export type PdfTextSpan = NonNullable<PdfPageDescriptor["text_blocks"]>[number];

/** Order fragments by their visual baseline, then by horizontal position. */
export function groupTextLines(parts: PdfTextSpan[]): PdfTextSpan[][] {
  const lines: Array<{ baseline: number; size: number; spans: PdfTextSpan[] }> = [];
  for (const part of parts) {
    const baseline = part.origin?.[1] ?? (part.bounds.y + part.bounds.height * 0.8);
    const size = part.size || part.bounds.height || 10;
    const line = lines.find((candidate) => Math.abs(candidate.baseline - baseline) <= Math.min(candidate.size, size) * 0.35);
    if (line) line.spans.push(part);
    else lines.push({ baseline, size, spans: [part] });
  }
  lines.sort((left, right) => left.baseline - right.baseline);
  return lines.map((line) => line.spans.sort((left, right) => left.bounds.x - right.bounds.x));
}

export function paragraphAlignment(parts: NonNullable<PdfPageDescriptor["text_blocks"]>): "left" | "justify" {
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

