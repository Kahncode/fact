import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { layoutGraph, type Placed } from "@/lib/graph-layout";
import { buildGraph } from "@/lib/run-graph";
import { STANDARD, stepsOf } from "@/test/run-graph";

const SIZE = { width: 176, height: 64 };
const NOW = new Date("2026-11-01T12:00:00Z");

function lay(steps: Schemas["StepOut"][], width: number, finished = false): Placed {
  const graph = buildGraph(STANDARD, { steps, finished }, NOW);
  const taller = new Map(graph.nodes.filter((n) => n.limitNote).map((n) => [n.stage, 20]));
  return layoutGraph(graph, SIZE, width, taller);
}

const at = (placed: Placed, stage: string) => placed.positions.get(stage) ?? { x: NaN, y: NaN };

test.each([1200, 600, 300])("a run moves no node of its graph, %i px across", (width) => {
  const fresh = lay([], width);
  const limit = { outputs: { limit: { note: "the last 60 min changed nothing" } } };
  const runs = [
    lay(stepsOf("implement", "lint!", "implement"), width),
    lay(stepsOf("implement", "checkpoint", "lint", "test", "review", "address", "lint"), width),
    lay(stepsOf("implement", "lint", "review", "needs_human", "answer", "learn"), width),
    lay(
      stepsOf("implement", "lint").map((step) => ({ ...step, ...limit })),
      width,
      true,
    ),
    lay(stepsOf("implement", "a_stage_of_no_manifest"), width),
  ];
  for (const placed of runs) {
    for (const [stage, position] of fresh.positions)
      expect(placed.positions.get(stage), stage).toEqual(position);
    expect(placed.paths.get("fix_ci->open_pr")).toBe(fresh.paths.get("fix_ci->open_pr"));
  }
});

test("the main path wraps in rows, alternative paths hang under their stage and the box comes last", () => {
  const placed = lay([], 1200);

  expect(at(placed, "lint").y).toBe(at(placed, "prepare").y);
  expect(at(placed, "test")).toEqual({ x: 0, y: at(placed, "review").y });
  expect(at(placed, "address").x).toBe(at(placed, "review").x);
  expect(at(placed, "address").y).toBeGreaterThan(at(placed, "review").y);
  // two under one stage: one under the other
  const ci = ["wait_for_ci", "fix_ci", "rerun_ci"].map((stage) => at(placed, stage));
  expect(new Set(ci.map(({ x }) => x)).size).toBe(1);
  expect(ci.map(({ y }) => y)).toEqual(ci.map(({ y }) => y).sort((a, b) => a - b));
  const last = at(placed, "follow_ups");
  expect(at(placed, "needs_human")).toEqual({ x: last.x + 272, y: last.y });
  expect(placed.notes.map(({ stage, text }) => [stage, text])).toEqual([
    ["review_reply", "↺ back to Implement"],
  ]);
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
  // stages of the main path, an alternative path and one with others under it asked
  const placed = lay(
    stepsOf("implement", "needs_human", "review", "needs_human", "fix_ci", "needs_human"),
    width,
  );

  expect(placed.paths.has("fix_ci->needs_human")).toBe(true);
  for (const [edge, path] of placed.paths) {
    for (const [stage, { x, y }] of placed.positions) {
      const inside = pointsOf(path).filter(
        ([px, py]) =>
          px > x + 1 && px < x + SIZE.width - 1 && py > y + 1 && py < y + SIZE.height - 1,
      );
      expect(inside, `${edge} over ${stage}`).toEqual([]);
    }
  }
});
