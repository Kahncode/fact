import type { Point } from "@/lib/graph-paths";
import type { GraphShape, Loop } from "@/lib/graph-shape";
import type { Graph, GraphNode } from "@/lib/run-graph";

// Where the run graph's nodes go (docs/spec/ui-runs.md, Run graph): the main path in rows that wrap like text, each row
// holding as many stages as fit the canvas's width, the rows evened out. Under a row run the ways back of its failed
// stages, then the chips of the steps off the main path, each under its stage. The stages the workflow does not
// declare, which only a run brings, go on rows of their own under the rest, so they move no other.

export interface Size {
  width: number;
  height: number;
}

/** A node's place; `row` and `column` are those of the stage a chip hangs under. */
export interface Box extends Point, Size {
  row: number;
  column: number;
  /** Its column's left edge, which a chip stands in from. */
  left: number;
  chip: boolean;
}

export interface Grid {
  /** A main-path node's size, before any grows. */
  size: Size;
  columns: number;
  /** Each row's top, the bottom of its tallest node, and its bottom under everything in it. */
  rows: { top: number; under: number; bottom: number }[];
  /** Every node, by id. */
  boxes: Map<string, Box>;
  /** How far under its row each loop within a row or out of it runs, by `source->target`: 0 for the closest. */
  lanes: Map<string, number>;
}

export const COLUMN_GAP = 44;
export const ROW_GAP = 44; // under everything in a row, where the main path wraps and the ways back run
export const LANE = 24; // from a row's nodes to the first loop under them
export const LANE_STEP = 12; // to each next one
const LANE_ROOM = 8; // under the last loop
const CHIP_INDENT = 20; // room for the arrow into it
const CHIP_HEIGHT = 28;
const CHIP_HEIGHT_BACK = 44; // with the line naming the stage it goes back to
const CHIP_TOP = 10;
const CHIP_GAP = 6;
export const MAX_CANVAS = 720; // the canvas's height cap

interface Cell {
  column: number;
  row: number;
}

/** How many stages a row holds: what fits `available`, the rows evened out. */
function columnsFor(cells: number, size: Size, available: number | undefined): number {
  const step = size.width + COLUMN_GAP;
  const fit = available ? Math.max(1, Math.floor((available + COLUMN_GAP) / step)) : cells;
  return Math.max(1, Math.ceil(cells / Math.ceil(cells / Math.max(1, fit))));
}

/** Each main-path and unlisted stage's column and row. */
function cellsOf(shape: GraphShape, columns: number): Map<string, Cell> {
  const cell = (at: number) => ({ column: at % columns, row: Math.floor(at / columns) });
  const after = Math.ceil(shape.main.length / columns) * columns;
  return new Map([
    ...shape.main.map((stage, at) => [stage, cell(at)] as const),
    ...shape.unlisted.map((stage, at) => [stage, cell(after + at)] as const),
  ]);
}

interface Span extends Cell {
  key: string;
  low: number;
  level: number;
}

/** The loops under each row, the shorter closer to it, so one spanning others goes under them. */
function spansOf(loops: readonly Loop[], cells: ReadonlyMap<string, Cell>): Span[] {
  const spans = loops.flatMap(({ source, target }) => {
    const from = cells.get(source);
    if (!from) return [];
    const to = cells.get(target);
    const low = to?.row === from.row ? Math.min(to.column, from.column) : from.column;
    return [{ ...from, key: `${source}->${target}`, low, level: 0 }];
  });
  spans.sort((a, b) => a.column - a.low - (b.column - b.low));
  spans.forEach((span, at) => {
    const under = spans
      .slice(0, at)
      .filter((o) => o.row === span.row && o.low <= span.column && span.low <= o.column);
    span.level = Math.max(-1, ...under.map((other) => other.level)) + 1;
  });
  return spans;
}

/** How far under a stage its chips start, past the loops running there. */
function roomUnder(spans: readonly Span[], { row, column }: Cell): number {
  const over = spans.filter((s) => s.row === row && s.low <= column && column <= s.column);
  return Math.max(0, ...over.map(({ level }) => LANE + level * LANE_STEP + LANE_ROOM));
}

/** The chips under a stage, one under the other from `y`. */
function chipBoxes(chips: readonly GraphNode[], stage: Box, y: number): [string, Box][] {
  let top = y;
  return chips.map((chip) => {
    const box = {
      ...stage,
      x: stage.left + CHIP_INDENT,
      y: top,
      width: stage.width - CHIP_INDENT,
      height: chip.backTo === undefined ? CHIP_HEIGHT : CHIP_HEIGHT_BACK,
      chip: true,
    };
    top += box.height + CHIP_GAP;
    return [chip.id, box];
  });
}

/**
 * Place the graph's nodes, those of the main path of `size`, wrapped to fit `available` pixels across (one row when
 * unknown). `taller` is how much each node grows down past `size`, where it does.
 */
export function gridOf(
  { shape, nodes }: Pick<Graph, "shape" | "nodes">,
  size: Size,
  available: number | undefined,
  taller: ReadonlyMap<string, number>,
): Grid {
  const columns = columnsFor(shape.main.length || shape.unlisted.length, size, available);
  const cells = cellsOf(shape, columns);
  const spans = spansOf(shape.loops, cells);
  const boxes = new Map<string, Box>();
  const rows: Grid["rows"] = [];
  const grown = (stage: string) => size.height + (taller.get(stage) ?? 0);
  for (let row = 0; row <= Math.max(-1, ...[...cells.values()].map((c) => c.row)); row++) {
    const top = (rows.at(-1)?.bottom ?? -ROW_GAP) + ROW_GAP;
    const inRow = [...cells].filter(([, cell]) => cell.row === row);
    const under = top + Math.max(...inRow.map(([stage]) => grown(stage)));
    let bottom = under;
    for (const [stage, cell] of inRow) {
      const x = cell.column * (size.width + COLUMN_GAP);
      const at = { x, y: top, width: size.width, height: grown(stage) };
      const box = { ...at, ...cell, left: x, chip: false };
      const room = roomUnder(spans, cell);
      const hanging = nodes.filter((node) => node.under === stage);
      const chips = chipBoxes(hanging, box, under + Math.max(room, CHIP_TOP));
      for (const [id, placed] of [[stage, box] as const, ...chips]) boxes.set(id, placed);
      bottom = Math.max(bottom, under + room, ...chips.map(([, { y, height }]) => y + height));
    }
    rows.push({ top, under, bottom });
  }
  const lanes = new Map(spans.map(({ key, level }) => [key, level]));
  return { size, columns, rows, boxes, lanes };
}
