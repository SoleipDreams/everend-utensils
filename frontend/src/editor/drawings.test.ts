import { describe, expect, it } from "vitest";
import { drawingSegments, type DrawingOps } from "./drawings";

const ops: DrawingOps = { save: 1, restore: 2, transform: 3, paintFormXObjectBegin: 4, paintFormXObjectEnd: 5, constructPath: 6, endPath: 7, setFillRGBColor: 8, setStrokeRGBColor: 9, stroke: 10, closeStroke: 11, fill: 12, eoFill: 13 };
/** PDF coordinates start at the bottom of a page of 400 points. */
const base = [1, 0, 0, -1, 0, 400];
const read = (...calls: Array<[number, unknown[]?]>) => drawingSegments({ fnArray: calls.map(([name]) => name), argsArray: calls.map(([, args]) => args || []) }, ops, base);
const line = (paint: number): [number, unknown[]] => [ops.constructPath, [paint, [new Float32Array([0, 10, 100, 1, 60, 100])]]];

describe("lines of a page", () => {
  it("reads lines and boxes in page points", () => {
    expect(read(line(ops.stroke))).toEqual([{ x: 10, y: 300, width: 50, height: 0 }]);
    const square = new Float32Array([0, 0, 0, 1, 20, 0, 1, 20, 10, 1, 0, 10, 4]);
    expect(read([ops.constructPath, [ops.stroke, [square]]])).toHaveLength(4);
  });

  it("applies and restores the transformations, also inside a form", () => {
    const segments = read([ops.save], [ops.transform, [2, 0, 0, 2, 0, 0]], line(ops.stroke), [ops.restore], [ops.paintFormXObjectBegin, [[1, 0, 0, 1, 5, 0]]], line(ops.stroke), [ops.paintFormXObjectEnd], line(ops.stroke));
    expect(segments.map(({ x, y, width }) => [x, y, width])).toEqual([[20, 200, 100], [15, 300, 50], [10, 300, 50]]);
  });

  it("ignores clips and what is painted in white", () => {
    expect(read(line(ops.endPath))).toEqual([]);
    expect(read([ops.setFillRGBColor, ["#ffffff"]], line(ops.fill))).toEqual([]);
    expect(read([ops.setStrokeRGBColor, ["#ffffff"]], line(ops.stroke), [ops.setStrokeRGBColor, ["#112233"]], line(ops.stroke))).toHaveLength(1);
  });
});
