import { expect, test } from "vitest";

import { fitBox, moveBox, resizeBox, type Edges } from "@/lib/use-popup-box";

// Where the chat over the page may go (docs/spec/ui-chats.md, A chat over any page): always whole inside the window.

const WINDOW = { width: 1400, height: 900 };
const BOX = { left: 500, top: 200, width: 400, height: 500 };

test("moved past the window's edges, it stops 8 px from them at its size", () => {
  expect(moveBox(BOX, -2000, -2000, WINDOW)).toEqual({ ...BOX, left: 8, top: 8 });
  expect(moveBox(BOX, 2000, 2000, WINDOW)).toEqual({ ...BOX, left: 992, top: 392 });
});

test.each<[string, Edges, number, number, typeof BOX]>([
  ["the left edge", { x: -1, y: 0 }, -100, 50, { ...BOX, left: 400, width: 500 }],
  ["the bottom right corner", { x: 1, y: 1 }, 100, 50, { ...BOX, width: 500, height: 550 }],
  [
    "the top left, to its smallest",
    { x: -1, y: -1 },
    900,
    900,
    { left: 540, top: 300, width: 360, height: 400 },
  ],
  [
    "the bottom right, to the window",
    { x: 1, y: 1 },
    900,
    900,
    { ...BOX, width: 892, height: 692 },
  ],
  [
    "the top left, to the window",
    { x: -1, y: -1 },
    -900,
    -900,
    { left: 8, top: 8, width: 892, height: 692 },
  ],
])("resized from %s, the opposite edges stay", (_, edges, dx, dy, expected) => {
  expect(resizeBox(BOX, edges, dx, dy, WINDOW)).toEqual(expected);
});

test("left in a larger window, it is brought whole into this one", () => {
  const kept = { right: 1800, top: 1000, width: 900, height: 1200 };
  expect(fitBox(kept, { width: 1024, height: 600 })).toEqual({
    left: 8,
    top: 8,
    width: 900,
    height: 584,
  });
});
