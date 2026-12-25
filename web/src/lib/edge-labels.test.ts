import { expect, test } from "vitest";

import { edgeShares, labelPoint } from "@/lib/edge-labels";

const edge = (source: string, target: string) => ({ source, target });
const counted = (source: string, target: string, runs: number) => ({ source, target, runs });
const DRAWN = [edge("a", "b"), edge("a", "c"), edge("a", "d"), edge("b", "c"), edge("c", "d")];

test("a stage's shares add up to 100%, with none on an edge every run took", () => {
  const counts = [
    counted("a", "b", 4),
    counted("a", "c", 4),
    counted("a", "d", 4),
    counted("b", "c", 12),
    counted("a", "not drawn", 9),
  ];

  expect([...edgeShares(DRAWN, counts, 12)]).toEqual([
    ["a->b", "34%"],
    ["a->c", "33%"],
    ["a->d", "33%"],
  ]);
});

test("too few runs say nothing about an edge", () => {
  const counts = [counted("a", "b", 5), counted("a", "c", 4)];

  expect(edgeShares(DRAWN, counts, 9).size).toBe(0);
  expect(edgeShares(DRAWN, counts, 10).size).toBe(2);
});

test("an edge never reads 100% while another way out was taken", () => {
  const counts = [counted("a", "b", 299), counted("a", "c", 1)];

  expect([...edgeShares(DRAWN, counts, 300)]).toEqual([
    ["a->b", ">99%"],
    ["a->c", "<1%"],
  ]);
});

test("a label stands by the longest stretch of its edge: near its start, at the top of an arc", () => {
  expect(labelPoint("M 0 100 L 10 100 Q 20 100, 20 110 L 20 400")).toEqual({ x: 38, y: 150 });
  expect(labelPoint("M 0 100 C 0 20, 200 20, 200 100")).toEqual({ x: 100, y: 33 });
});
