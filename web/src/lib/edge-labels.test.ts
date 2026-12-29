import { expect, test } from "vitest";

import { edgeShares } from "@/lib/edge-labels";

const counted = (source: string, target: string, runs: number) => ({ source, target, runs });

test("a stage's shares add up to 100%, 100% on the only way taken", () => {
  const counts = [
    counted("a", "b", 4),
    counted("a", "c", 4),
    counted("a", "d", 4),
    counted("b", "c", 12),
    counted("a", "e", 0),
  ];

  expect([...edgeShares(counts)]).toEqual([
    ["a->b", "34%"],
    ["a->c", "33%"],
    ["a->d", "33%"],
    ["b->c", "100%"],
  ]);
});

test("an edge never reads 100% while another way out was taken", () => {
  const counts = [counted("a", "b", 299), counted("a", "c", 1)];

  expect([...edgeShares(counts)]).toEqual([
    ["a->b", ">99%"],
    ["a->c", "<1%"],
  ]);
});
