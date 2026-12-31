import { describe, expect, it } from "vitest";
import { currentBookmarks, insertBookmark, moveBookmark, removeBookmark, shiftBookmark } from "./bookmarks";
import { layoutPages, PAGE_GAP, pageAt } from "./pageLayout";
import type { PdfBookmark, PdfInspection, PdfPageDescriptor } from "./types";

const list = (...items: Array<[string, number]>): PdfBookmark[] => items.map(([title, level]) => ({ title, level, page_id: "source-0" }));
const shape = (items: PdfBookmark[]) => items.map((item) => `${item.level}${item.title}`).join(" ");
const page = (id: string, rotation = 0): PdfPageDescriptor => ({ id, kind: "source", width: 300, height: 400, rotation });

describe("bookmarks", () => {
  const tree = list(["A", 1], ["a1", 2], ["a2", 2], ["B", 1]);

  it("moves, nests and removes a bookmark with the ones below it", () => {
    expect(shape(moveBookmark(tree, 0, 1).list)).toBe("1B 1A 2a1 2a2");
    expect(shape(moveBookmark(tree, 3, -1).list)).toBe("1B 1A 2a1 2a2");
    expect(moveBookmark(tree, 2, 1).list).toBe(tree);
    expect(shape(shiftBookmark(tree, 3, 1))).toBe("1A 2a1 2a2 2B");
    expect(shiftBookmark(tree, 0, 1)).toBe(tree);
    expect(shape(removeBookmark(tree, 0))).toBe("1a1 1a2 1B");
    const inserted = insertBookmark(tree, 0, "nuevo", "source-1");
    expect([shape(inserted.list), inserted.index]).toEqual(["1A 2a1 2a2 1nuevo 1B", 3]);
  });

  it("starts from the original ones and leaves out removed pages", () => {
    const inspection = { pages: [page("source-0"), page("source-1")], table_of_contents: [[1, "Uno", 1], [2, "Dos", 2], [1, "Grupo", -1]] } as unknown as PdfInspection;
    expect(currentBookmarks({}, inspection, inspection.pages).map((item) => item.page_id)).toEqual(["source-0", "source-1", null]);
    expect(shape(currentBookmarks({}, inspection, [page("source-1")]))).toBe("1Dos 1Grupo");
    expect(currentBookmarks({ bookmarks: [] }, inspection, inspection.pages)).toEqual([]);
  });
});

describe("continuous layout", () => {
  it("stacks turned pages and finds the page at a height", () => {
    const layout = layoutPages([page("a"), page("b", 90), page("c")], 2);
    expect(layout.tops).toEqual([0, 800 + PAGE_GAP, 1400 + 2 * PAGE_GAP]);
    expect(layout.width).toBe(800);
    expect([-50, 0, 801, 830, 99999].map((y) => pageAt(layout, y))).toEqual([0, 0, 0, 1, 2]);
  });
});
