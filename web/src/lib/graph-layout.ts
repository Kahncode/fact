import { Graph as Dagre, layout } from "@dagrejs/dagre";

import type { Graph } from "@/lib/run-graph";

// The run graph's layout: dagre's layered left-to-right layout (`@dagrejs/dagre`: small, synchronous, and its dummy
// nodes route an edge that skips stages around them, so a skip or a branch takes its own row instead of drawing over
// the stages between). Only forward edges shape the layers, so the stages keep their order; an edge going back (a
// loop) is drawn as an arc above the row it spans. Nothing is folded or merged: every stage is a node.

export interface Size {
  width: number;
  height: number;
}

export interface Placed {
  /** Top-left corner of each node, by stage. */
  positions: Map<string, { x: number; y: number }>;
  /** The polyline of each forward edge (`source->target`), from the source's right side to the target's left. */
  routes: Map<string, { x: number; y: number }[]>;
  /** The top of each back edge's arc (`source->target`): above every node between its ends. */
  arcs: Map<string, number>;
  width: number;
  height: number;
}

const RANK_GAP = 64;
const NODE_GAP = 36;
const ARC_LIFT = 32;

function arcTop(
  placed: Placed["positions"],
  from: number,
  to: number,
  order: readonly string[],
): number {
  const [low, high] = from < to ? [from, to] : [to, from];
  const tops = order.slice(low, high + 1).map((stage) => placed.get(stage)?.y ?? 0);
  return Math.min(...tops) - ARC_LIFT;
}

/** Lay the graph out with nodes of `size`. */
export function layoutGraph(graph: Graph, size: Size): Placed {
  const dagre = new Dagre({ multigraph: false });
  dagre.setGraph({ rankdir: "LR", ranksep: RANK_GAP, nodesep: NODE_GAP, marginx: 0, marginy: 0 });
  dagre.setDefaultEdgeLabel(() => ({}));
  for (const node of graph.nodes) dagre.setNode(node.stage, { ...size });
  for (const edge of graph.edges) {
    // a chain edge weighs more, so the stages' own path stays straight and skips bend around it
    if (!edge.back) dagre.setEdge(edge.source, edge.target, { weight: edge.loop ? 1 : 2 });
  }
  layout(dagre);
  const positions = new Map<string, { x: number; y: number }>();
  for (const node of graph.nodes) {
    const at = dagre.node(node.stage) as { x: number; y: number };
    positions.set(node.stage, { x: at.x - size.width / 2, y: at.y - size.height / 2 });
  }
  const routes = new Map<string, { x: number; y: number }[]>();
  const arcs = new Map<string, number>();
  const order = graph.nodes.map((node) => node.stage);
  for (const edge of graph.edges) {
    const key = `${edge.source}->${edge.target}`;
    if (edge.back) {
      arcs.set(
        key,
        arcTop(positions, order.indexOf(edge.source), order.indexOf(edge.target), order),
      );
    } else {
      const points = (
        dagre.edge(edge.source, edge.target) as { points?: { x: number; y: number }[] }
      ).points;
      routes.set(key, points ?? []);
    }
  }
  const label = dagre.graph() as { width?: number; height?: number };
  return { positions, routes, arcs, width: label.width ?? 0, height: label.height ?? 0 };
}

/** A smooth path through a left-to-right polyline: each segment an S-curve between its ends. */
export function smoothPath(points: readonly { x: number; y: number }[]): string {
  const [first, ...rest] = points;
  if (!first) return "";
  let path = `M ${String(first.x)} ${String(first.y)}`;
  let previous = first;
  for (const point of rest) {
    const middle = (previous.x + point.x) / 2;
    path += ` C ${String(middle)} ${String(previous.y)}, ${String(middle)} ${String(point.y)}, ${String(point.x)} ${String(point.y)}`;
    previous = point;
  }
  return path;
}
