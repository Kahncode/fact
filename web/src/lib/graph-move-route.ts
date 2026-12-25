import { ROW_GAP } from "@/lib/graph-grid";
import { roundedPath, type Point } from "@/lib/graph-paths";
import type { Router } from "@/lib/graph-routes";
import type { GraphEdge } from "@/lib/run-graph";

// The edge of a move only runs know (`@/lib/run-graph`, `move`), which may go from any stage to any other: up into the
// gutter above its row, along it (by the left margin to another row) and down into the target. A stage under another, or
// in the "From any agent step" box, is left and reached by the gap at its left, past what stands above it.

const SIDE = 20; // how far left of its node such an edge runs

/** One end of the edge: the points from the node's border to the gutter above it. */
function climb(stage: string, at: number, boxed: readonly string[], router: Router): Point[] {
  const { size, cells } = router.grid;
  const node = router.at(stage);
  const cell = cells.get(stage);
  // the box and the stages no manifest lists have no cell: just above them
  const top = boxed.includes(stage) ? router.at(boxed[0] ?? stage) : node;
  const gutter = cell ? router.gutter(cell.row) : top.y - ROW_GAP / 2;
  if ((cell?.depth ?? 0) === 0 && !boxed.includes(stage)) {
    const x = node.x + size.width * at;
    return [
      { x, y: node.y },
      { x, y: gutter },
    ];
  }
  const side = node.x - SIDE * Math.max(1, cell?.depth ?? 1);
  const y = node.y + size.height * at;
  return [
    { x: node.x, y },
    { x: side, y },
    { x: side, y: gutter },
  ];
}

export function movePath(
  { source, target }: GraphEdge,
  boxed: readonly string[],
  router: Router,
): string {
  const out = climb(source, 0.55, boxed, router);
  const into = climb(target, 0.45, boxed, router).reverse();
  const from = out.at(-1);
  const to = into[0];
  if (!from || !to) return "";
  const { cells } = router.grid;
  const row = cells.get(source)?.row;
  if (row !== undefined && cells.get(target)?.row === row)
    return roundedPath([...out, { x: to.x, y: from.y }, ...into.slice(1)]);
  const margin = router.margin();
  return roundedPath([...out, { x: margin, y: from.y }, { x: margin, y: to.y }, ...into]);
}
