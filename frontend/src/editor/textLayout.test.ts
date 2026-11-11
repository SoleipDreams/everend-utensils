import { describe, expect, it } from "vitest";
import { groupTextLines, paragraphAlignment, type PdfTextSpan } from "./textLayout";

function span(text: string, x: number, y: number, width: number, baseline: number): PdfTextSpan {
  return { text, bounds: { x, y, width, height: 11 }, origin: [x, baseline], font: "Arial", size: 10, color: 0 };
}

describe("paragraph layout", () => {
  it("orders mixed-font fragments by their shared baseline and x position", () => {
    const left = span("left", 10, 40, 30, 50);
    const right = span("bold", 40, 38, 30, 50);
    const next = span("next", 10, 52, 30, 62);
    expect(groupTextLines([right, next, left])).toEqual([[left, right], [next]]);
  });

  it("recognizes justified lines with a shorter last line", () => {
    expect(paragraphAlignment([span("first", 10, 10, 100, 20), span("second", 10, 22, 99, 32), span("last", 10, 34, 50, 44)])).toBe("justify");
    expect(paragraphAlignment([span("first", 10, 10, 60, 20), span("second", 10, 22, 99, 32), span("last", 10, 34, 50, 44)])).toBe("left");
  });
});
