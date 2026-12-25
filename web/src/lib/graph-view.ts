import type { Placed } from "@/lib/graph-layout";
import { MAX_CANVAS, type Size } from "@/lib/graph-grid";
import type { Point } from "@/lib/graph-paths";

// How tall the run graph's canvas is and where its view centers (`run-graph`).

export const MARGIN = 32; // around the graph, inside the canvas
export const ABOVE = 28; // more at its top and bottom, for the edges over the first row and under the last

/** The canvas's height: the graph's, up to a cap. */
export function canvasHeight(placed: Placed): number {
  return Math.min(Math.max(placed.height + 2 * (MARGIN + ABOVE), 200), MAX_CANVAS);
}

/**
 * Where the view centers on a stage: across, on the graph's middle while its rows fit the canvas (they are wrapped to);
 * down, on the stage but never past the graph's ends, so following the run or picking a stage moves the view only when
 * it must.
 */
export function centerOn(
  placed: Placed,
  size: Size,
  available: number,
  stage: string | undefined,
): Point | undefined {
  const at = stage ? placed.positions.get(stage) : undefined;
  if (!at) return undefined;
  const half = canvasHeight(placed) / 2 - MARGIN - ABOVE;
  const y = Math.max(half, Math.min(at.y + size.height / 2, placed.height - half));
  return {
    x: placed.width <= available ? placed.width / 2 : at.x + size.width / 2,
    y: placed.height <= 2 * half ? placed.height / 2 : y,
  };
}

/** Where the view centers: a run's cursor stage, or the workflow alone's middle (Insights, no `cursor`). */
export function viewCenter(
  placed: Placed,
  size: Size,
  available: number,
  run: { cursor: string | undefined } | undefined,
): Point | undefined {
  if (!run) return { x: placed.width / 2, y: placed.height / 2 };
  return centerOn(placed, size, available, run.cursor);
}
