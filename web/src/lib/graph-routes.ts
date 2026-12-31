import { COLUMN_GAP, LANE, LANE_STEP, type Box, type Grid } from "@/lib/graph-grid";
import type { GraphEdge } from "@/lib/graph-moves";
import { roundedPath, type Point } from "@/lib/graph-paths";

// The run graph's edges once its nodes are placed (`@/lib/graph-grid`). No edge crosses a node: it runs under a row,
// over it, or in the gap beside a column. A failed stage's way back leaves from its bottom, under the row; any other way
// back, and a jump ahead, goes over it. A chip is entered at its left and left at its right, like a stage. Edges sharing
// one of those each take their own lane.

const WRAP = 22; // how far past a row's ends the main path runs to the next row
const WRAP_DROP = 12; // and how far under it
const STEM_INDENT = 6;
const LOOP_END = { first: 14, step: 10 }; // left of a stage's middle, where the loops under its row end
const OVER = [9, 16, 23]; // above a row
const BESIDE = [14, 20, 26, 32, 38]; // left of a column
const BESIDE_FIRST = [10, 16, 28, 34, 40]; // left of the first one, clear of the main path wrapping into it
const PAST = [32, 26, 20, 38, 14]; // the same places, those closest to the column before first
const PAST_LAST = [10, 16, 28, 34]; // right of the last one, clear of the main path wrapping out of it
const UP_RIGHT = [0.8, 0.92, 0.68]; // where a chip's way back to its own stage ends up that stage's right side
const DOWN_SIDE = [0.78, 0.92, 0.26]; // where edges end down a stage's left side, clear of the main path
const ALONG_TOP = [0.5, 0.42, 0.58]; // and along its top

interface Router {
  grid: Grid;
  /** A corridor's first free place, over again once they are all taken. */
  take: (corridor: string, places: readonly number[]) => number;
}

function routerOf(grid: Grid): Router {
  const used = new Map<string, Map<number, number>>();
  return {
    grid,
    take: (corridor, places) => {
      const taken = used.get(corridor) ?? new Map<number, number>();
      used.set(corridor, taken);
      const times = (place: number) => taken.get(place) ?? 0;
      const least = Math.min(...places.map(times));
      const place = places.find((one) => times(one) === least) ?? 0;
      taken.set(place, least + 1);
      return place;
    },
  };
}

const middle = (box: Box) => box.y + box.height / 2;
const center = (box: Box) => box.x + box.width / 2;

/** Along the main path: straight on, or under the row to the next one's left. */
function nextPath(from: Box, to: Box, { size, columns, rows }: Grid): Point[] {
  const out = { x: from.x + from.width, y: from.y + size.height / 2 };
  const into = { x: to.x, y: to.y + size.height / 2 };
  if (from.row === to.row) return [out, into];
  const bottom = rows[from.row]?.bottom ?? 0;
  if (columns === 1 && bottom === from.y + from.height)
    return [
      { x: center(from), y: bottom },
      { x: center(to), y: to.y },
    ];
  return [
    out,
    { x: out.x + WRAP, y: out.y },
    { x: out.x + WRAP, y: bottom + WRAP_DROP },
    { x: into.x - WRAP, y: bottom + WRAP_DROP },
    { x: into.x - WRAP, y: into.y },
    into,
  ];
}

/** Down from a stage to a chip under it. */
function stemPath(from: Box, to: Box): Point[] {
  const x = from.x + STEM_INDENT;
  return [
    { x, y: from.y + from.height },
    { x, y: middle(to) },
    { x: to.x, y: middle(to) },
  ];
}

/** Left of a box's column. */
function beside({ column, left }: Box, { take }: Router): number {
  return left - take(`beside:${String(column)}`, column === 0 ? BESIDE_FIRST : BESIDE);
}

/** Right of a box's column, in the gap it shares with the left of the next one. */
function past({ column, left }: Box, { grid, take }: Router): number {
  const right = left + grid.size.width;
  const corridor = `beside:${String(column + 1)}`;
  if (column === grid.columns - 1) return right + take(corridor, PAST_LAST);
  return right + COLUMN_GAP - take(corridor, PAST);
}

/** Out of a node to over its row: from a chip's right, a failed stage's bottom, or straight up from any other. */
function outOf(from: Box, lane: number | undefined, over: number, router: Router): Point[] {
  if (!from.chip && lane === undefined) {
    const x = from.x + from.width * 0.65;
    return [
      { x, y: from.y },
      { x, y: over },
    ];
  }
  if (from.chip) {
    const gap = past(from, router);
    return [
      { x: from.x + from.width, y: middle(from) },
      { x: gap, y: middle(from) },
      { x: gap, y: over },
    ];
  }
  const gap = beside(from, router);
  const under = (router.grid.rows[from.row]?.under ?? 0) + LANE + (lane ?? 0) * LANE_STEP;
  return [
    { x: center(from), y: from.y + from.height },
    { x: center(from), y: under },
    { x: gap, y: under },
    { x: gap, y: over },
  ];
}

/** From a chip's right up to the right side of the stage it hangs under. */
function upPath(from: Box, to: Box, router: Router): Point[] {
  const gap = past(from, router);
  const cell = `${String(to.row)}:${String(to.column)}`;
  const y = to.y + router.grid.size.height * router.take(`right:${cell}`, UP_RIGHT);
  return [
    { x: from.x + from.width, y: middle(from) },
    { x: gap, y: middle(from) },
    { x: gap, y },
    { x: to.x + to.width, y },
  ];
}

/** Over other stages, ahead or back: under the row for a failed one's way back within it, else over the row. */
function backPath(edge: GraphEdge, from: Box, to: Box, router: Router): Point[] {
  const { grid, take } = router;
  const lane = edge.route === "loop" ? (grid.lanes.get(edge.id) ?? 0) : undefined;
  const sameRow = from.row === to.row && !to.chip;
  if (from.chip && sameRow && from.column === to.column) return upPath(from, to, router);
  if (lane !== undefined && sameRow) {
    const y = (grid.rows[from.row]?.under ?? 0) + LANE + lane * LANE_STEP;
    const x = center(to) - LOOP_END.first - lane * LOOP_END.step;
    return [
      { x: center(from), y: from.y + from.height },
      { x: center(from), y },
      { x, y },
      { x, y: to.y + to.height },
    ];
  }
  const over = (grid.rows[from.row]?.top ?? 0) - take(`over:${String(from.row)}`, OVER);
  const out = outOf(from, lane, over, router);
  const cell = `${String(to.row)}:${String(to.column)}`;
  if (sameRow) {
    const x = to.x + to.width * take(`top:${cell}`, ALONG_TOP);
    return [...out, { x, y: over }, { x, y: to.y }];
  }
  const side = beside(to, router);
  const y = to.chip ? middle(to) : to.y + grid.size.height * take(`side:${cell}`, DOWN_SIDE);
  return [...out, { x: side, y: over }, { x: side, y }, { x: to.x, y }];
}

/** Each edge's path, by its id. */
export function edgePaths(edges: readonly GraphEdge[], grid: Grid): Map<string, string> {
  const router = routerOf(grid);
  return new Map(
    edges.flatMap((edge) => {
      const from = grid.boxes.get(edge.source);
      const to = grid.boxes.get(edge.target);
      if (!from || !to) return [];
      const points = {
        next: () => nextPath(from, to, grid),
        stem: () => stemPath(from, to),
        jump: () => backPath(edge, from, to, router),
        loop: () => backPath(edge, from, to, router),
        back: () => backPath(edge, from, to, router),
      }[edge.route]();
      return [[edge.id, roundedPath(points)] as const];
    }),
  );
}
