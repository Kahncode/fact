import { expect, test } from "vitest";

import { edgeShares } from "@/lib/edge-labels";

const counted = (source: string, target: string, runs: number) => ({ source, target, runs });

test("a stage's shares add up to 100%, with none on an edge every run took", () => {
  const counts = [
    counted("a", "b", 4),
    counted("a", "c", 4),
    counted("a", "d", 4),
    counted("b", "c", 12),
    counted("a", "e", 0),
  ];

  expect([...edgeShares(counts, 12)]).toEqual([
    ["a->b", "34%"],
    ["a->c", "33%"],
    ["a->d", "33%"],
  ]);
});

test("too few runs say nothing about an edge", () => {
  const counts = [counted("a", "b", 5), counted("a", "c", 4)];

  expect(edgeShares(counts, 9).size).toBe(0);
  expect(edgeShares(counts, 10).size).toBe(2);
});

test("an edge never reads 100% while another way out was taken", () => {
  const counts = [counted("a", "b", 299), counted("a", "c", 1)];

  expect([...edgeShares(counts, 300)]).toEqual([
    ["a->b", ">99%"],
    ["a->c", "<1%"],
  ]);
});
