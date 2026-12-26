import {
  ARC_STACK,
  COLUMN_GAP,
  LANE,
  NODE_GAP,
  ROW_GAP,
  type Cell,
  type Grid,
} from "@/lib/graph-grid";
import { movePath } from "@/lib/graph-move-route";
import { arcPath, roundedPath, smoothPath, type Point } from "@/lib/graph-paths";
import type { Graph, GraphEdge } from "@/lib/run-graph";

// The run graph's edges once its nodes are placed (`@/lib/graph-grid`). No edge crosses a node: it runs where none
// stands, which is a row's gutter (above it), its band (between the main path and the alternative paths under it), the
// gap between two columns, and the left margin. Edges sharing a gutter, a band or the margin each take their own lane.

const ARC_LIFT = 44; // how high a loop within a row pulls
const SIDE = 14; // how far from a node an edge turns up or down its column's gap

export interface Router {
  grid: Grid;
  at: (stage: string) => Point;
  cell: (stage: string) => Cell;
  /** A node's bottom, lower where it grew. */
  bottom: (stage: string) => number;
  /** A lane in the gutter above a row (the last one is under every row). */
  gutter: (row: number) => number;
  /** A lane between a row's main path and what hangs under it. */
  band: (row: number) => number;
  /** A lane up the left margin. */
  margin: () => number;
  /** How many alternative paths hang under the main path's stage in a cell. */
  under: (cell: Cell) => number;
}

/** 0, then 10, -10, 20, ...: each edge in a corridor beside the ones before it. */
function lanes() {
  const used = new Map<number, number>();
  return (corridor: number) => {
    const count = used.get(corridor) ?? 0;
    used.set(corridor, count + 1);
    return (count % 2 === 0 ? -1 : 1) * Math.ceil(count / 2) * LANE;
  };
}

function routerOf(grid: Grid, taller: ReadonlyMap<string, number>): Router {
  const { size, rows } = grid;
  const inGutter = lanes();
  const inBand = lanes();
  let margins = 0;
  const at = (stage: string) => grid.positions.get(stage) ?? { x: 0, y: 0 };
  const deepest = new Map<string, number>();
  for (const { row, column, depth } of grid.cells.values()) {
    const key = `${String(row)}:${String(column)}`;
    deepest.set(key, Math.max(deepest.get(key) ?? 0, depth));
  }
  return {
    grid,
    at,
    cell: (stage) => grid.cells.get(stage) ?? { column: 0, row: 0, depth: 0 },
    bottom: (stage) => at(stage).y + size.height + (taller.get(stage) ?? 0),
    gutter: (row) => {
      const above = rows[row - 1];
      return (above ? above.bottom : -ROW_GAP) + ROW_GAP / 2 + inGutter(row);
    },
    band: (row) => (rows[row]?.top ?? 0) + size.height + NODE_GAP / 2 + inBand(row),
    margin: () => -COLUMN_GAP / 2 - LANE * (2 + margins++),
    under: ({ row, column }) => deepest.get(`${String(row)}:${String(column)}`) ?? 0,
  };
}

/** Along the main path: straight on, or through the gutter under the row to the next one's left. */
function nextPath({ source, target }: GraphEdge, router: Router): string {
  const { size, columns } = router.grid;
  const from = router.at(source);
  const to = router.at(target);
  const out = { x: from.x + size.width, y: from.y + size.height / 2 };
  const into = { x: to.x, y: to.y + size.height / 2 };
  const { row } = router.cell(source);
  if (router.cell(target).row === row) return smoothPath([out, into]);
  if (columns === 1 && router.under(router.cell(source)) === 0) {
    const x = from.x + size.width / 2;
    return roundedPath([
      { x, y: router.bottom(source) },
      { x, y: to.y },
    ]);
  }
  const y = router.gutter(row + 1);
  const right = out.x + COLUMN_GAP / 2;
  const left = into.x - COLUMN_GAP / 2;
  return roundedPath([
    out,
    { x: right, y: out.y },
    { x: right, y },
    { x: left, y },
    { x: left, y: into.y },
    into,
  ]);
}

/** Down from a stage to an alternative path under it; past the ones above it, by the gap at its right. */
function leavePath({ source, target }: GraphEdge, back: boolean, router: Router): string {
  const { size } = router.grid;
  const from = router.at(source);
  const to = router.at(target);
  const { depth } = router.cell(target);
  const y = router.bottom(source);
  if (depth === 1) {
    const x = from.x + size.width * (back ? 0.3 : 0.5);
    return roundedPath([
      { x, y },
      { x, y: to.y },
    ]);
  }
  const x = from.x + size.width * 0.92;
  const gap = from.x + size.width + SIDE * depth;
  const across = from.y + size.height + NODE_GAP * 0.3;
  const into = to.y + size.height * 0.65;
  return roundedPath([
    { x, y },
    { x, y: across },
    { x: gap, y: across },
    { x: gap, y: into },
    { x: to.x + size.width, y: into },
  ]);
}

/** Back up to the stage an alternative path hangs under. */
function ownReturnPath({ source, target }: GraphEdge, router: Router): string {
  const { size } = router.grid;
  const from = router.at(source);
  const to = router.at(target);
  const { depth } = router.cell(source);
  const end = router.bottom(target);
  if (depth === 1) {
    const x = from.x + size.width * 0.7;
    return roundedPath([
      { x, y: from.y },
      { x, y: end },
    ]);
  }
  const x = to.x + size.width * 0.8;
  const gap = from.x + size.width + SIDE * (depth - 1);
  const across = to.y + size.height + NODE_GAP * 0.65;
  const out = from.y + size.height * 0.35;
  return roundedPath([
    { x: from.x + size.width, y: out },
    { x: gap, y: out },
    { x: gap, y: across },
    { x, y: across },
    { x, y: end },
  ]);
}

/** Whether nothing hangs under the main path between two columns of a row, the first included. */
function clearUnder(router: Router, row: number, from: number, to: number): boolean {
  for (let column = from; column < to; column++)
    if (router.under({ row, column, depth: 0 }) > 0) return false;
  return true;
}

/** From an alternative path back up into the bottom of the main-path stage it returns to. */
function returnPath(edge: GraphEdge, router: Router): string {
  const { size } = router.grid;
  const from = router.at(edge.source);
  const cell = router.cell(edge.source);
  const target = router.cell(edge.target);
  if (cell.row === target.row && cell.column === target.column) return ownReturnPath(edge, router);
  const end = {
    // in one column the main path runs down the middle: beside it
    x: router.at(edge.target).x + size.width * (router.grid.columns === 1 ? 0.3 : 0.5),
    y: router.bottom(edge.target),
  };
  const y = from.y + size.height / 2;
  if (cell.row === target.row) {
    const after = target.column > cell.column;
    const start = { x: after ? from.x + size.width : from.x, y };
    if (!after && clearUnder(router, cell.row, target.column, cell.column))
      return `M ${String(start.x)} ${String(y)} C ${String(end.x)} ${String(y)}, ${String(end.x)} ${String(y)}, ${String(end.x)} ${String(end.y)}`;
    const gap = start.x + (after ? SIDE : -SIDE) * cell.depth;
    const across = router.band(cell.row);
    return roundedPath([start, { x: gap, y }, { x: gap, y: across }, { x: end.x, y: across }, end]);
  }
  // to another row: out to the left margin, along it, and by that row's gutter up into the stage
  const margin = router.margin();
  const gap = from.x - SIDE * cell.depth;
  const band = clearUnder(router, cell.row, 0, cell.column) ? undefined : router.band(cell.row);
  const across = router.under(target) > 0 ? router.band(target.row) : router.gutter(target.row + 1);
  return roundedPath([
    { x: from.x, y },
    ...(band === undefined
      ? [{ x: margin, y }]
      : [
          { x: gap, y },
          { x: gap, y: band },
          { x: margin, y: band },
        ]),
    { x: margin, y: across },
    { x: end.x, y: across },
    end,
  ]);
}

/** A failure's way back: an arc above the row, or by the gutters and the left margin to another row. */
function loopPath({ source, target }: GraphEdge, router: Router): string {
  const { size, arcs } = router.grid;
  const start = { x: router.at(source).x + size.width * 0.65, y: router.at(source).y };
  const end = { x: router.at(target).x + size.width * 0.35, y: router.at(target).y };
  const from = router.cell(source);
  const to = router.cell(target);
  const level = arcs.get(`${source}->${target}`);
  if (level !== undefined) return arcPath(start, end, start.y - ARC_LIFT - level * ARC_STACK);
  // into an alternative path, above it is its row's band, which it reaches past the ones over it by the gap
  const out = router.gutter(from.row);
  const into = to.depth > 0 ? router.band(to.row) : router.gutter(to.row);
  const margin = router.margin();
  const gap = router.at(target).x - SIDE * to.depth;
  const arrive =
    to.depth > 1
      ? [
          { x: gap, y: into },
          { x: gap, y: end.y + size.height / 2 },
          { x: router.at(target).x, y: end.y + size.height / 2 },
        ]
      : [{ x: end.x, y: into }, end];
  return roundedPath([
    start,
    { x: start.x, y: out },
    { x: margin, y: out },
    { x: margin, y: into },
    ...arrive,
  ]);
}

/** Down from the stage that asked to its row's gutter, along it, and into the box from the left. */
function askPath({ source, target }: GraphEdge, noted: boolean, router: Router): string {
  const { size } = router.grid;
  const from = router.at(source);
  const to = router.at(target);
  const cell = router.cell(source);
  const start = { x: from.x + size.width * 0.85, y: router.bottom(source) };
  const across = router.gutter(cell.row + 1);
  const left = to.x - COLUMN_GAP / 2 + SIDE; // beside the edges into the main path's stages, not over them
  const into = { x: to.x, y: to.y + size.height / 2 };
  const down: Point[] = [start];
  if (router.under(cell) > cell.depth) {
    // past what hangs under it: by the gap at its right, or at its left when a note stands at the right
    const gap = noted ? from.x - COLUMN_GAP / 4 : from.x + size.width + COLUMN_GAP / 2;
    const turn = from.y + size.height + NODE_GAP / 2;
    down.push({ x: start.x, y: turn }, { x: gap, y: turn }, { x: gap, y: across });
  } else down.push({ x: start.x, y: across });
  return roundedPath([...down, { x: left, y: across }, { x: left, y: into.y }, into]);
}

function answerPath({ source, target }: GraphEdge, router: Router): string {
  const x = router.at(source).x + router.grid.size.width / 2;
  return roundedPath([
    { x, y: router.bottom(source) },
    { x, y: router.at(target).y },
  ]);
}

/** Each edge's path, by `source->target`. */
export function edgePaths(
  graph: Pick<Graph, "shape" | "edges">,
  grid: Grid,
  taller: ReadonlyMap<string, number>,
): Map<string, string> {
  const router = routerOf(grid, taller);
  const { alternatives } = graph.shape;
  const pathOf = (edge: GraphEdge): string => {
    switch (edge.route) {
      case "next":
        return nextPath(edge, router);
      case "leave": {
        const path = alternatives.find((other) => other.stage === edge.target);
        return leavePath(edge, path?.returnsTo === edge.source, router);
      }
      case "return":
        return returnPath(edge, router);
      case "loop":
        return loopPath(edge, router);
      case "ask": {
        const noted = alternatives.some((path) => path.leavesFrom === edge.source && path.note);
        return askPath(edge, noted, router);
      }
      case "answer":
        return answerPath(edge, router);
      case "move":
        return movePath(edge, graph.shape.anyAgentStep, router);
    }
  };
  return new Map(graph.edges.map((edge) => [`${edge.source}->${edge.target}`, pathOf(edge)]));
}
