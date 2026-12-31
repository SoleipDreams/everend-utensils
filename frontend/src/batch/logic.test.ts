import { describe, expect, it } from "vitest";
import type { Tool } from "../types";
import { applyItemEvent, batchModeOf, cleanParameters, compatible, extensionOf, groupByKind, mergePaths, movePath, pendingItems, repeatedFolders, sortPaths, unfinished, validPageRanges } from "./logic";

const tool = (operation_id: string, extensions: string[], extra: Partial<Tool> = {}): Tool => ({ operation_id, label: operation_id, category: "", description: "", extensions, min_files: 1, max_files: null, parameters: [], dependency_hint: null, execution_mode: "batch", ...extra });
const tools = [tool("convert_video", [".mp4", ".mpg"]), tool("audio_to_text", [".mp3"]), tool("images_to_pdf", [".png", ".mpg"]), tool("extract_images", [".pdf"])];

describe("batch logic", () => {
  it("reads extensions without being fooled by folder names", () => {
    expect(extensionOf("C:\\a.b\\README")).toBe("");
    expect(extensionOf("/x/Report.Final.PDF")).toBe(".pdf");
  });
  it("tells apart files with the same name by their folder", () => {
    expect([...repeatedFolders(["C:\\a\\x.pdf", "C:\\b\\X.pdf", "C:\\b\\y.pdf"])]).toEqual([["C:\\a\\x.pdf", "a"], ["C:\\b\\X.pdf", "b"]]);
  });
  it("adds, moves and sorts files", () => {
    expect(mergePaths(["a", "b"], ["b", "c"])).toEqual(["a", "b", "c"]);
    expect(movePath(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(movePath(["a", "b"], 0, -1)).toEqual(["a", "b"]);
    expect(sortPaths(["p10.pdf", "p2.pdf"])).toEqual(["p2.pdf", "p10.pdf"]);
  });
  it("groups a mixed selection by type", () => {
    expect(groupByKind(["a.pdf", "b.png", "c.mpg", "d.txt", "e.pdf"], tools)).toEqual([
      { kind: "pdf", paths: ["a.pdf", "e.pdf"] }, { kind: "image", paths: ["b.png"] }, { kind: "video", paths: ["c.mpg"] }, { kind: "other", paths: ["d.txt"] },
    ]);
  });
  it("respects how many files a tool takes", () => {
    expect(compatible(tools[3], ["a.pdf", "b.pdf"])).toBe(true);
    expect(compatible(tool("merge_pdfs", [".pdf"], { min_files: 2 }), ["a.pdf"])).toBe(false);
    expect(compatible(tool("crop_image", [".png"], { max_files: 1 }), ["a.png", "b.png"])).toBe(false);
    expect(batchModeOf(tool("merge_pdfs", [".pdf"]))).toBe("combine");
    expect(batchModeOf(tool("x", [], { batch_mode: "single" }))).toBe("single");
  });
  it("validates page ranges", () => {
    for (const value of ["", "3", "1-3,5,8-", " 1 - 2 , 4 "]) expect(validPageRanges(value)).toBe(true);
    for (const value of ["0", "5-2", "a", "1,,2", "1;2"]) expect(validPageRanges(value)).toBe(false);
    expect(cleanParameters({ pages_per_file: 1, page_ranges: " " })).toEqual({ pages_per_file: 1 });
  });
  it("tracks each file and keeps the ones that need a retry", () => {
    let items = pendingItems(["a.pdf", "b.pdf", "c.pdf"]);
    items = applyItemEvent(items, { index: 0, file: "a.pdf", status: "completed", output_files: ["a.png"] });
    items = applyItemEvent(items, { index: 1, file: "b.pdf", status: "failed", error: "damaged" });
    expect(unfinished(items).map((item) => [item.input, item.status])).toEqual([["b.pdf", "failed"], ["c.pdf", "pending"]]);
    expect(applyItemEvent(items, { index: 9, status: "failed" })).toBe(items);
  });
});
