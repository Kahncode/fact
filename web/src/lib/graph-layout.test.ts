import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { layoutGraph, type Placed } from "@/lib/graph-layout";
import { buildGraph } from "@/lib/run-graph";
import { STANDARD, stepsOf } from "@/test/run-graph";

const SIZE = { width: 192, height: 64 };
const NOW = new Date("2026-11-01T12:00:00Z");

function lay(steps: Schemas["StepOut"][], width: number, finished = false): Placed {
  const graph = buildGraph(STANDARD, { steps, outcome: null, finished }, NOW);
  const taller = new Map(graph.nodes.filter((n) => n.limitNote).map((n) => [n.stage, 20]));
  return layoutGraph(graph, SIZE, width, taller);
}

const at = (placed: Placed, stage: string) => placed.boxes.get(stage) ?? { x: NaN, y: NaN };

test.each([1200, 600, 300])("a run moves no node of its graph, %i px across", (width) => {
  const fresh = lay([], width);
  const runs = [
    lay(stepsOf("implement", "lint!", "implement"), width),
    lay(stepsOf("implement", "checkpoint", "lint", "test", "review", "address", "lint"), width),
    lay(stepsOf("implement", "a_stage_of_no_manifest"), width),
  ];
  for (const placed of runs)
    for (const [stage, box] of fresh.boxes) expect(placed.boxes.get(stage), stage).toEqual(box);
});

test("the main path wraps in rows and the steps off it hang under their stage", () => {
  const placed = lay(stepsOf("review", "needs_human"), 1200);

  expect(at(placed, "lint").y).toBe(at(placed, "prepare").y);
  expect(at(placed, "review").x).toBe(at(placed, "prepare").x);
  expect(at(placed, "review").y).toBeGreaterThan(at(placed, "lint").y);
  const under = ["wait_for_ci", "fix_ci", "rerun_ci"].map((stage) => at(placed, stage).y);
  expect(under).toEqual([...under].sort((a, b) => a - b));
  const review = at(placed, "review");
  expect(at(placed, "needs_human@review").y).toBeGreaterThan(at(placed, "address").y);
  for (const chip of ["address", "needs_human@review"]) {
    expect(at(placed, chip).x).toBeGreaterThanOrEqual(review.x);
    expect(at(placed, chip).x).toBeLessThan(review.x + SIZE.width);
  }
});

test.each([1200, 300])("a chip is left at its right, %i px across", (width) => {
  const ran = stepsOf("review", "address", "lint", "wait_for_ci", "rerun_ci", "wait_for_ci");
  const placed = lay(ran, width);

  for (const [chip, back] of [
    ["address", "lint"],
    ["rerun_ci", "wait_for_ci"], // the stage it hangs under
  ] as const) {
    const [start] = pointsOf(placed.paths.get(`${chip}->${back}`) ?? "");
    const box = placed.boxes.get(chip);
    expect(start?.[0], chip).toBe(box && box.x + box.width);
  }
});

/** The points of an SVG path of `M`, `L`, `Q` and `C` commands, its curves sampled. */
function pointsOf(path: string): [number, number][] {
  const points: [number, number][] = [];
  for (const [, command = "", rest = ""] of path.matchAll(/([MLQC])([^MLQC]*)/g)) {
    const n = (rest.match(/-?[\d.]+/g) ?? []).map(Number);
    const given = Array.from({ length: n.length / 2 }, (_, i) => [n[2 * i], n[2 * i + 1]]);
    const control = command === "M" ? given : [points.at(-1), ...given];
    for (let step = 0; step <= 40; step++) {
      let level = control as [number, number][];
      while (level.length > 1)
        level = level.slice(1).map(([x, y], i) => {
          const [px, py] = level[i] ?? [0, 0];
          return [px + ((x - px) * step) / 40, py + ((y - py) * step) / 40];
        });
      if (level[0]) points.push(level[0]);
    }
  }
  return points;
}

test.each([1200, 900, 600, 300])("no edge crosses a node, %i px across", (width) => {
  // failures, alternative steps and ways back over several rows, a question asked from each
  const ran = stepsOf(
    ...["implement", "lint!", "implement", "lint", "test!", "implement", "needs_human", "lint"],
    ...["test", "review", "needs_human", "address", "lint", "test", "review", "learn", "open_pr"],
    ...["wait_for_ci!", "fix_ci", "needs_human", "open_pr", "wait_for_ci", "classify"],
    ...["sync_base", "resolve_conflicts", "wait_for_ci", "wait_for_review", "review_reply"],
    "implement",
  );
  const placed = lay(ran, width);

  expect(placed.paths.has("review_reply->implement")).toBe(true);
  for (const [edge, path] of placed.paths) {
    for (const [stage, { x, y, width: across, height }] of placed.boxes) {
      const inside = pointsOf(path).filter(
        ([px, py]) => px > x + 1 && px < x + across - 1 && py > y + 1 && py < y + height - 1,
      );
      expect(inside, `${edge} over ${stage}`).toEqual([]);
    }
  }
});
