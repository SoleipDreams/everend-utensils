import type { PdfBounds, PdfPageDescriptor } from "./types";

function channels(color: string) { return [1, 3, 5].map((start) => parseInt(color.slice(start, start + 2), 16)); }

function luminance(color: string) {
  const [red, green, blue] = channels(color).map((value) => { const part = value / 255; return part <= 0.03928 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(first: string, second: string) {
  const [low, high] = [luminance(first), luminance(second)].sort((left, right) => left - right);
  return (high + 0.05) / (low + 0.05);
}

const DARK = "#33404d";
/** Below this the letters cannot be told from what is behind them. */
const READABLE = 1.6;

/** Background for typing: the one of the page, unless the text would be invisible on it. */
export function editingBackground(textColors: string[], page: string | undefined): string {
  const colors = textColors.filter((color) => /^#[0-9a-f]{6}$/i.test(color));
  const background = page || "#ffffff";
  if (!colors.length || colors.every((color) => contrast(color, background) >= READABLE)) return background;
  const worst = (candidate: string) => Math.min(...colors.map((color) => contrast(color, candidate)));
  return worst(DARK) > worst("#ffffff") ? DARK : "#ffffff";
}

/** The most common color of an area. Letters cover less of it than their background. */
export function dominantColor(data: ArrayLike<number>): string | undefined {
  const counts = new Map<number, { count: number; color: string }>();
  let best: { count: number; color: string } | undefined;
  const step = Math.max(1, Math.floor(data.length / 4 / 20_000)) * 4;
  for (let index = 0; index + 3 < data.length; index += step) {
    const [red, green, blue] = [data[index], data[index + 1], data[index + 2]];
    const key = ((red >> 3) << 10) | ((green >> 3) << 5) | (blue >> 3);
    const entry = counts.get(key) || { count: 0, color: `#${[red, green, blue].map((value) => value.toString(16).padStart(2, "0")).join("")}` };
    entry.count += 1;
    counts.set(key, entry);
    if (!best || entry.count > best.count) best = entry;
  }
  return best?.color;
}

export function pageBackground(canvas: HTMLCanvasElement | null | undefined, page: PdfPageDescriptor, bounds: PdfBounds): string | undefined {
  const context = canvas?.width ? canvas.getContext("2d") : null;
  if (!canvas || !context) return undefined;
  const scaleX = canvas.width / page.width;
  const scaleY = canvas.height / page.height;
  const left = Math.max(0, Math.floor(bounds.x * scaleX));
  const top = Math.max(0, Math.floor(bounds.y * scaleY));
  const width = Math.min(canvas.width - left, Math.ceil(bounds.width * scaleX));
  const height = Math.min(canvas.height - top, Math.ceil(bounds.height * scaleY));
  if (width < 1 || height < 1) return undefined;
  try { return dominantColor(context.getImageData(left, top, width, height).data); } catch { return undefined; }
}
