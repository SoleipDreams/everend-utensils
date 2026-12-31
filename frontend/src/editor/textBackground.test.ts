import { describe, expect, it } from "vitest";
import { dominantColor, editingBackground } from "./textBackground";

describe("background while typing", () => {
  it("keeps the color of the page when the text can be read on it", () => {
    expect(editingBackground(["#ffffff"], "#12305f")).toBe("#12305f");
    expect(editingBackground(["#000000"], undefined)).toBe("#ffffff");
  });

  it("changes it when white or very light text would disappear", () => {
    for (const color of ["#ffffff", "#f4f4f4", "#ffffcc"]) expect(editingBackground([color], undefined)).toBe("#33404d");
    expect(editingBackground(["#101010"], "#000000")).toBe("#ffffff");
  });

  it("takes the most common color of the area, not the one of the letters", () => {
    const pixels = Array.from({ length: 100 }, (_, index) => index % 4 === 0 ? [255, 255, 255, 255] : [18, 48, 95, 255]).flat();
    expect(dominantColor(pixels)).toBe("#12305f");
    expect(dominantColor([])).toBeUndefined();
  });
});
