import { expect, it } from "vitest";
import { floatingPlace } from "./floating";

const area = { left: 100, top: 100, right: 700, bottom: 600 };
const size = { width: 300, height: 40 };

it("goes above the text, below it, or inside the visible area away from the caret", () => {
  expect(floatingPlace({ left: 200, top: 300, right: 400, bottom: 320 }, size, area)).toEqual({ left: 200, top: 230 });
  expect(floatingPlace({ left: 200, top: 120, right: 400, bottom: 140 }, size, area)).toEqual({ left: 200, top: 152 });
  const tall = { left: 200, top: 50, right: 400, bottom: 900 };
  expect(floatingPlace(tall, size, area, { left: 210, top: 130, right: 211, bottom: 145 })).toEqual({ left: 200, top: 552 });
  expect(floatingPlace(tall, size, area, { left: 210, top: 560, right: 211, bottom: 575 })).toEqual({ left: 200, top: 108 });
});

it("does not leave the area at the sides", () => {
  expect(floatingPlace({ left: 650, top: 300, right: 690, bottom: 320 }, size, area).left).toBe(392);
  expect(floatingPlace({ left: 20, top: 300, right: 90, bottom: 320 }, size, area).left).toBe(108);
});
