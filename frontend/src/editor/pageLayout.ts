import { displaySize } from "./geometry";
import type { PdfPageDescriptor } from "./types";

export const PAGE_GAP = 22;

export type PageLayout = { tops: number[]; heights: number[]; width: number; height: number };

/** Position of every page in the continuous view, so that only the visible ones have to exist. */
export function layoutPages(pages: PdfPageDescriptor[], zoom: number): PageLayout {
  const tops: number[] = [];
  const heights: number[] = [];
  let top = 0;
  let width = 0;
  for (const page of pages) {
    const size = displaySize(page);
    tops.push(top);
    heights.push(size.height * zoom);
    width = Math.max(width, size.width * zoom);
    top += size.height * zoom + PAGE_GAP;
  }
  return { tops, heights, width, height: Math.max(0, top - PAGE_GAP) };
}

/** Index of the page at a height; the gap below a page belongs to it. */
export function pageAt(layout: PageLayout, y: number): number {
  let low = 0;
  let high = layout.tops.length - 1;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (layout.tops[middle] <= y) low = middle; else high = middle - 1;
  }
  return Math.max(0, low);
}
