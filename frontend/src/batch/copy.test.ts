import { describe, expect, it } from "vitest";
import { languageOptions } from "../i18n";
import { batchCopy, type BatchCopy } from "./copy";
import type { BatchMode, FileKind } from "./logic";

const english = batchCopy("en");
const keys = Object.keys(english).sort() as Array<keyof BatchCopy>;
const counts = [0, 1, 2, 5];
const modes: BatchMode[] = ["each", "combine", "compare", "single"];
const kinds: FileKind[] = ["pdf", "image", "audio", "video", "other"];

/** Every text that a key can produce. */
function texts(copy: BatchCopy, key: keyof BatchCopy): string[] {
  const value = copy[key];
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.map((option) => option[1]);
  switch (key) {
    case "plan": return modes.flatMap((mode) => counts.map((count) => copy.plan(mode, count)));
    case "continueWith": return kinds.flatMap((kind) => counts.map((count) => copy.continueWith(kind, count)));
    case "remove": case "up": case "down": return [copy[key]("a.pdf")];
    default: return counts.map((count) => (value as (first: number, second: number) => string)(count, 5));
  }
}

describe.each(languageOptions.map((option) => option.value))("batch copy (%s)", (language) => {
  const copy = batchCopy(language);

  it("has its own text", () => {
    if (language !== "en") expect(copy.addFiles).not.toBe(english.addFiles);
  });

  it("has the same keys as English, of the same kind", () => {
    expect(Object.keys(copy).sort()).toEqual(keys);
    for (const key of keys) expect(typeof copy[key], key).toBe(typeof english[key]);
  });

  it("never gives an empty or broken text", () => {
    for (const key of keys) {
      for (const text of texts(copy, key)) {
        expect(text.trim(), key).not.toBe("");
        expect(text, key).not.toMatch(/undefined|NaN|\[object/);
      }
    }
  });

  it("keeps the option values in the same order", () => {
    for (const key of ["minSizeOptions", "dpiOptions", "compressionOptions"] as const) {
      expect(copy[key].map((option) => option[0]), key).toEqual(english[key].map((option) => option[0]));
    }
  });
});

describe("batch copy plurals", () => {
  it("uses the three Russian forms", () => {
    const { files } = batchCopy("ru");
    expect([1, 2, 5, 11, 21, 22].map(files)).toEqual(["1 файл", "2 файла", "5 файлов", "11 файлов", "21 файл", "22 файла"]);
  });

  it("treats zero as singular only where the language does", () => {
    expect(batchCopy("fr").files(0)).toBe("0 fichier");
    expect(batchCopy("de").files(0)).toBe("0 Dateien");
  });
});
