import { gridOf, type Box, type Size } from "@/lib/graph-grid";
import type { Point } from "@/lib/graph-paths";
import { edgePaths } from "@/lib/graph-routes";
import type { Graph } from "@/lib/run-graph";

// The run graph's layout: where its nodes go (`@/lib/graph-grid`), its edges between them (`@/lib/graph-routes`) and
// what is written beside a failed stage's way back. Nodes go where the shape and the canvas's width say: only a stage
// that asked a person, or that a limit stopped, makes its row taller.

export interface Placed {
  /** Every node's place, by id. */
  boxes: Map<string, Box>;
  /** Each edge's SVG path, by id. */
  paths: Map<string, string>;
  /** Where "Failed ×2" stands, by the id of its edge. */
  failures: Map<string, Point>;
  width: number;
  height: number;
}

const BESIDE_LOOP = { x: 8, y: 5 }; // from the bottom middle of the failed stage

/** Lay the graph out with nodes of `size`, wrapped to fit `available` pixels across (`gridOf`). */
export function layoutGraph(
  graph: Pick<Graph, "shape" | "nodes" | "edges">,
  size: Size,
  available?: number,
  taller: ReadonlyMap<string, number> = new Map(),
): Placed {
  const grid = gridOf(graph, size, available, taller);
  const failures = graph.edges.flatMap(({ id, source, route }) => {
    const box = route === "loop" ? grid.boxes.get(source) : undefined;
    if (!box) return [];
    const x = box.x + box.width / 2 + BESIDE_LOOP.x;
    return [[id, { x, y: box.y + box.height + BESIDE_LOOP.y }] as const];
  });
  return {
    boxes: grid.boxes,
    paths: edgePaths(graph.edges, grid),
    failures: new Map(failures),
    width: Math.max(0, ...[...grid.boxes.values()].map((box) => box.x + box.width)),
    height: grid.rows.at(-1)?.bottom ?? 0,
  };
}
