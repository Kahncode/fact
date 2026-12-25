import type { Point } from "@/lib/graph-paths";
import type { GraphShape, Loop } from "@/lib/graph-shape";

// Where the run graph's nodes go (docs/spec/ui-runs.md, Run graph): the main path in rows that wrap like text, each row
// holding as many stages as fit the canvas's width, fewer when that keeps the graph closer to the canvas's own
// proportions, and the rows evened out. An alternative path hangs under the stage it leaves from, a second one under the
// first. The stages any agent step can lead to sit in their own box after the last stage. The stages the workflow does
// not declare, which only a run brings, go on rows of their own under the rest, so they move no other.

export interface Size {
  width: number;
  height: number;
}

export interface Box extends Point, Size {}

/** Where a node stands: its column and row, and its place under the main path's node (0: on the main path). */
export interface Cell {
  column: number;
  row: number;
  depth: number;
}

export interface Grid {
  size: Size;
  columns: number;
  /** Each row's top, and its bottom under everything in it. */
  rows: { top: number; bottom: number }[];
  cells: Map<string, Cell>;
  positions: Map<string, Point>;
  /** How high each loop within a row arcs, by `source->target`: 0, or one more than the arcs it spans. */
  arcs: Map<string, number>;
  /** The box's top-left cell, when the workflow has one. */
  box: Box | undefined;
}

export const COLUMN_GAP = 96;
export const NODE_GAP = 48; // between a stage and an alternative path under it
export const ROW_GAP = 88; // the gutter between rows, where wrapping edges run
export const LANE = 10; // between edges sharing a gutter
export const ARC_STACK = 20; // between loops whose spans overlap
const BOX_GAP = 24; // between the box's nodes
const BOX_TITLE = 30; // above the box's first node
const BOX_PADDING = 12;
export const MAX_CANVAS = 560; // the canvas's height cap

/** How many stages a row holds: what fits `available`, fewer to near the canvas's proportions, rows evened out. */
function columnsFor(cells: number, size: Size, pitch: number, available: number | undefined) {
  if (!available) return Math.max(1, cells);
  const step = size.width + COLUMN_GAP;
  const fit = Math.max(1, Math.floor((available + COLUMN_GAP) / step));
  const aspect = available / MAX_CANVAS;
  const balanced = Math.max(3, Math.ceil(Math.sqrt((cells * pitch * aspect) / step)));
  const columns = Math.max(1, Math.min(cells, fit, balanced));
  return Math.ceil(cells / Math.ceil(cells / columns));
}

function cellsOf(shape: GraphShape, columns: number): Map<string, Cell> {
  const cells = new Map<string, Cell>();
  shape.main.forEach((stage, at) => {
    cells.set(stage, { column: at % columns, row: Math.floor(at / columns), depth: 0 });
  });
  const under = new Map<string, number>();
  for (const { stage, leavesFrom } of shape.alternatives) {
    const depth = (under.get(leavesFrom) ?? 0) + 1;
    under.set(leavesFrom, depth);
    const from = cells.get(leavesFrom);
    if (from) cells.set(stage, { ...from, depth });
  }
  return cells;
}

/** The arcs of the loops within a row, the shorter first, so one spanning others goes above them. */
function arcsOf(loops: readonly Loop[], cells: ReadonlyMap<string, Cell>): Map<string, number> {
  const spans = loops.flatMap(({ source, target }) => {
    const from = cells.get(source);
    const to = cells.get(target);
    if (from === undefined || to?.row !== from.row || from.depth + to.depth > 0) return [];
    const low = Math.min(from.column, to.column);
    return [{ key: `${source}->${target}`, low, high: Math.max(from.column, to.column) }];
  });
  spans.sort((a, b) => a.high - a.low - (b.high - b.low));
  const placed: { low: number; high: number; level: number }[] = [];
  return new Map(
    spans.map(({ key, low, high }) => {
      const crossed = placed.filter((arc) => arc.low <= high && low <= arc.high);
      const level = Math.max(0, ...crossed.map((arc) => arc.level + 1));
      placed.push({ low, high, level });
      return [key, level];
    }),
  );
}

/** Each row's extent: as deep as its alternative paths or its box, with room above for the box's title and its arcs. */
function rowsOf(
  shape: GraphShape,
  size: Size,
  cells: ReadonlyMap<string, Cell>,
  arcs: ReadonlyMap<string, number>,
  columns: number,
): { top: number; bottom: number }[] {
  const declared = shape.main.length + (shape.anyAgentStep.length > 0 ? 1 : 0);
  const boxRow = shape.anyAgentStep.length > 0 ? Math.floor(shape.main.length / columns) : -1;
  const boxed = shape.anyAgentStep.length * (size.height + BOX_GAP) - BOX_GAP + BOX_PADDING;
  const rows: { top: number; bottom: number }[] = [];
  for (let row = 0; row < Math.ceil(declared / columns); row++) {
    const depths = [...cells.values()].filter((cell) => cell.row === row).map((cell) => cell.depth);
    const deep = size.height + Math.max(0, ...depths) * (NODE_GAP + size.height);
    const levels = [...arcs]
      .filter(([key]) => cells.get(key.split("->")[0] ?? "")?.row === row)
      .map(([, level]) => level * ARC_STACK);
    const room = Math.max(0, ...levels, row === boxRow ? ROW_GAP / 4 : 0);
    const above = rows.at(-1);
    const top = above ? above.bottom + ROW_GAP + room : 0;
    rows.push({ top, bottom: top + (row === boxRow ? Math.max(deep, boxed) : deep) });
  }
  return rows;
}

export function gridOf(shape: GraphShape, size: Size, available: number | undefined): Grid {
  const declared = shape.main.length + (shape.anyAgentStep.length > 0 ? 1 : 0);
  const deep = shape.alternatives.length > 0 ? NODE_GAP + size.height : 0;
  const pitch = size.height + deep + ROW_GAP;
  const columns = columnsFor(declared || shape.unlisted.length, size, pitch, available);
  const cells = cellsOf(shape, columns);
  const arcs = arcsOf(shape.loops, cells);
  const rows = rowsOf(shape, size, cells, arcs, columns);
  const x = (column: number) => column * (size.width + COLUMN_GAP);
  const positions = new Map<string, Point>();
  for (const [stage, { column, row, depth }] of cells) {
    const y = (rows[row]?.top ?? 0) + depth * (size.height + NODE_GAP);
    positions.set(stage, { x: x(column), y });
  }
  const slot = {
    x: x(shape.main.length % columns),
    y: rows[Math.floor(shape.main.length / columns)]?.top ?? 0,
  };
  shape.anyAgentStep.forEach((stage, at) => {
    positions.set(stage, { x: slot.x, y: slot.y + at * (size.height + BOX_GAP) });
  });
  const under = rows.at(-1);
  shape.unlisted.forEach((stage, at) => {
    const y = (under ? under.bottom + ROW_GAP : 0) + Math.floor(at / columns) * pitch;
    positions.set(stage, { x: x(at % columns), y });
  });
  const tall = shape.anyAgentStep.length * (size.height + BOX_GAP) - BOX_GAP;
  const box = {
    x: slot.x - BOX_PADDING,
    y: slot.y - BOX_TITLE,
    width: size.width + 2 * BOX_PADDING,
    height: BOX_TITLE + tall + BOX_PADDING,
  };
  return {
    size,
    columns,
    rows,
    cells,
    positions,
    arcs,
    box: shape.anyAgentStep.length > 0 ? box : undefined,
  };
}
