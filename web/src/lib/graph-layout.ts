import { COLUMN_GAP, gridOf, type Box, type Grid, type Size } from "@/lib/graph-grid";
import { edgePaths } from "@/lib/graph-routes";
import type { Point } from "@/lib/graph-paths";
import type { AlternativePath } from "@/lib/graph-shape";
import type { Graph } from "@/lib/run-graph";

// The run graph's layout: where its nodes go (`@/lib/graph-grid`), its edges between them (`@/lib/graph-routes`), and
// the box and notes beside them. Nodes go where the shape and the canvas's width say, never where a run is: the edges a
// run adds, and a node taller for what a limit did, move none of them.

export interface Note extends Point {
  stage: string;
  text: string;
}

export interface Placed {
  /** Top-left corner of each node, by stage. */
  positions: Map<string, Point>;
  /** Each edge's SVG path (`source->target`). */
  paths: Map<string, string>;
  box: Box | undefined;
  notes: Note[];
  width: number;
  height: number;
}

const NOTE_LINE = 16;
const NOTE_GAP = 8; // between a node and its note

/** What an alternative path going further back says of it: at its right, or under it when something stands there. */
function notesOf(alternatives: readonly AlternativePath[], grid: Grid): Note[] {
  const { size, columns, cells, positions, box } = grid;
  const step = size.width + COLUMN_GAP;
  return alternatives.flatMap(({ stage, note }) => {
    const at = positions.get(stage);
    const cell = cells.get(stage);
    if (!note || !at || !cell) return [];
    const boxed =
      box && box.x > at.x && box.x < at.x + step && at.y < box.y + box.height && at.y > box.y;
    const beside = [...cells.values()].some(
      (other) =>
        other.row === cell.row && other.column === cell.column + 1 && other.depth === cell.depth,
    );
    const under = Boolean(boxed) || beside || cell.column === columns - 1;
    const place = under
      ? { x: at.x, y: at.y + size.height + NOTE_GAP / 2 }
      : { x: at.x + size.width + NOTE_GAP, y: at.y + (size.height - NOTE_LINE) / 2 };
    return [{ stage, text: note, ...place }];
  });
}

/**
 * Lay the graph out with nodes of `size`, wrapped to fit `available` pixels across (one row when unknown). `taller` is
 * how much each node grows down past `size`, where it does: its edges leave from its own bottom.
 */
export function layoutGraph(
  graph: Pick<Graph, "shape" | "edges">,
  size: Size,
  available?: number,
  taller: ReadonlyMap<string, number> = new Map(),
): Placed {
  const grid = gridOf(graph.shape, size, available);
  const right = [...grid.positions.values()].map((at) => at.x + size.width);
  const bottom = [...grid.positions.values()].map((at) => at.y + size.height);
  const grown = taller.get(graph.shape.anyAgentStep.at(-1) ?? "") ?? 0;
  return {
    positions: grid.positions,
    paths: edgePaths(graph, grid, taller),
    box: grid.box && { ...grid.box, height: grid.box.height + grown },
    notes: notesOf(graph.shape.alternatives, grid),
    width: Math.max(0, ...right),
    height: Math.max(0, ...bottom),
  };
}
