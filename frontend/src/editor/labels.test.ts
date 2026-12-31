import { describe, expect, it } from "vitest";
import { languageOptions } from "../i18n";
import { copyFor } from "./labels";

const english: Record<string, unknown> = copyFor("en");
const keys = Object.keys(english).sort();
const placeholders = (text: unknown) => (String(text).match(/\{\{?\w*\}?\}|%[sd]/g) ?? []).sort();
// Functions are called with numbers standing in for their parameters.
const render = (entry: unknown) => typeof entry === "function"
  ? entry(...Array.from({ length: entry.length }, (_, index) => index + 2))
  : entry;

describe.each(languageOptions.map(({ value }) => value))("editor labels: %s", (language) => {
  const labels: Record<string, unknown> = copyFor(language);

  it("has the same keys as English", () => {
    expect(Object.keys(labels).sort()).toEqual(keys);
  });

  it("has non-empty text with the same placeholders", () => {
    for (const key of keys) {
      const text = render(labels[key]);
      expect(typeof text, key).toBe("string");
      expect(String(text).trim(), key).not.toBe("");
      expect(placeholders(text), key).toEqual(placeholders(render(english[key])));
    }
  });
});

it("translates every language instead of falling back to English", () => {
  for (const { value } of languageOptions.filter((option) => option.value !== "en")) {
    expect(copyFor(value).cancel, value).not.toBe(copyFor("en").cancel);
  }
});
