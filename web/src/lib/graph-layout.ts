import { Graph as Dagre, layout } from "@dagrejs/dagre";

import { arcPath, roundedPath, smoothPath, type Point } from "@/lib/graph-paths";
import type { Graph, GraphEdge } from "@/lib/run-graph";

// The run graph's layout: dagre's layered left-to-right layout (`@dagrejs/dagre`: small, synchronous, and its dummy
// nodes route an edge that skips stages around them, so a skip or a branch takes its own lane instead of drawing over
// the stages between), then wrapped into rows like text, so a long workflow fills the canvas rather than running off
// in one line: each row holds as many layers as fit the canvas's width, fewer when that keeps the graph closer to
// the canvas's own proportions, and the rows are evened out. An edge to a later row leaves its source to the right,
// runs down to the gutter below its row, along it, and into its target from the left. Only forward edges shape the
// layers, so the stages keep their order; an edge going back (a loop) arcs above the stages it spans, arcs that
// overlap stacked one above the other; a loop back to an earlier row goes up the left margin.

export interface Size {
  width: number;
  height: number;
}

export interface Placed {
  /** Top-left corner of each node, by stage. */
  positions: Map<string, Point>;
  /** Each edge's SVG path (`source->target`), from its source's handle to its target's. */
  paths: Map<string, string>;
  width: number;
  height: number;
}

const RANK_GAP = 96;
const NODE_GAP = 48;
const ROW_GAP = 88; // the gutter between rows, where wrapping edges run
const LANE = 10; // between edges sharing a gutter
const ARC_LIFT = 44;
const ARC_STACK = 20; // between loops whose spans overlap
const MAX_CANVAS = 560; // the canvas's height cap (`run-graph`), for its proportions

interface Wrap {
  columns: number; // layers per row
  pitch: number; // a row's height plus the gutter
  step: number; // a layer's width plus the gap
}

/** Dagre's layout of the forward edges: node centers, each edge's points, the layers' extent. */
function layered(graph: Graph, size: Size) {
  const dagre = new Dagre({ multigraph: false });
  dagre.setGraph({ rankdir: "LR", ranksep: RANK_GAP, nodesep: NODE_GAP, marginx: 0, marginy: 0 });
  dagre.setDefaultEdgeLabel(() => ({}));
  for (const node of graph.nodes) dagre.setNode(node.stage, { ...size });
  for (const edge of graph.edges) {
    // a chain edge weighs more, so the stages' own path stays straight and skips bend around it
    if (!edge.back) dagre.setEdge(edge.source, edge.target, { weight: edge.loop ? 1 : 2 });
  }
  layout(dagre);
  const centers = new Map(
    graph.nodes.map((node) => [node.stage, dagre.node(node.stage) as Point] as const),
  );
  const points = (edge: GraphEdge) =>
    (dagre.edge(edge.source, edge.target) as { points?: Point[] } | undefined)?.points ?? [];
  const label = dagre.graph() as { height?: number };
  return { centers, points, height: label.height ?? size.height };
}

/** How many layers a row holds: what fits `available`, fewer to near the canvas's proportions, rows evened out. */
function columnsFor(layers: number, step: number, pitch: number, available: number | undefined) {
  if (!available) return layers;
  const fit = Math.max(1, Math.floor((available + RANK_GAP) / step));
  const aspect = available / MAX_CANVAS;
  const balanced = Math.max(3, Math.ceil(Math.sqrt((layers * pitch * aspect) / step)));
  const columns = Math.max(1, Math.min(layers, fit, balanced));
  return Math.ceil(layers / Math.ceil(layers / columns));
}

/** Where a point of dagre's single row lands once wrapped. */
function wrapPoint(point: Point, layer: number, wrap: Wrap): Point {
  const row = Math.floor(layer / wrap.columns);
  return { x: point.x - row * wrap.columns * wrap.step, y: point.y + row * wrap.pitch };
}

/** A node's handles (as `run-graph` declares them): the sides for forward edges, the top for loops. */
function handlesOf(at: Point, size: Size) {
  return {
    out: { x: at.x + size.width, y: at.y + size.height / 2 },
    in: { x: at.x, y: at.y + size.height / 2 },
    loopOut: { x: at.x + size.width * 0.65, y: at.y },
    loopIn: { x: at.x + size.width * 0.35, y: at.y },
  };
}

/** Lays out each edge once the nodes are wrapped. */
function edgePaths(
  graph: Graph,
  size: Size,
  wrap: Wrap,
  at: (stage: string) => { position: Point; layer: number },
  points: (edge: GraphEdge) => Point[],
): Map<string, string> {
  const rowOf = (stage: string) => Math.floor(at(stage).layer / wrap.columns);
  const gutters = new Map<number, number>(); // edges already in each gutter, for their lanes
  const lane = (gutter: number) => {
    const used = gutters.get(gutter) ?? 0;
    gutters.set(gutter, used + 1);
    return (used % 2 === 0 ? 1 : -1) * Math.ceil(used / 2) * LANE;
  };
  const arcs: { low: number; high: number; level: number }[] = [];
  let margins = 0; // loops already up the left margin, for their lanes
  const paths = new Map<string, string>();
  const backs = graph.edges.filter((edge) => edge.back);
  // shorter loops first, so a longer one spanning them arcs above them
  const span = (edge: GraphEdge) => Math.abs(at(edge.source).layer - at(edge.target).layer);
  backs.sort((a, b) => span(a) - span(b));
  for (const edge of graph.edges.filter((one) => !one.back)) {
    const source = handlesOf(at(edge.source).position, size).out;
    const target = handlesOf(at(edge.target).position, size).in;
    const from = rowOf(edge.source);
    const to = rowOf(edge.target);
    const key = `${edge.source}->${edge.target}`;
    if (from === to) {
      const layerOf = (point: Point) => Math.round(point.x / wrap.step);
      const inner = points(edge)
        .slice(1, -1)
        .map((point) => wrapPoint(point, layerOf(point), wrap));
      paths.set(key, smoothPath([source, ...inner, target]));
      continue;
    }
    const gutter = (from + 1) * wrap.pitch - ROW_GAP / 2 + lane(from + 1);
    const out = source.x + RANK_GAP / 2;
    const into = target.x - RANK_GAP / 2;
    paths.set(
      key,
      roundedPath([
        source,
        { x: out, y: source.y },
        { x: out, y: gutter },
        { x: into, y: gutter },
        { x: into, y: target.y },
        target,
      ]),
    );
  }
  for (const edge of backs) {
    const key = `${edge.source}->${edge.target}`;
    const source = at(edge.source);
    const target = at(edge.target);
    const start = handlesOf(source.position, size).loopOut;
    if (rowOf(edge.source) !== rowOf(edge.target)) {
      // back to an earlier row: up into the gutter above its row, out to the left margin (its own lane there), up it
      // to the gutter above the target's row, and down onto the target's top, never across the rows between
      const end = handlesOf(target.position, size).loopIn;
      const from = rowOf(edge.source) * wrap.pitch - ROW_GAP / 2 + lane(rowOf(edge.source));
      const to = rowOf(edge.target) * wrap.pitch - ROW_GAP / 2 + lane(rowOf(edge.target));
      const margin = -RANK_GAP / 2 - LANE * (2 + margins++);
      paths.set(
        key,
        roundedPath([
          start,
          { x: start.x, y: from },
          { x: margin, y: from },
          { x: margin, y: to },
          { x: end.x, y: to },
          end,
        ]),
      );
      continue;
    }
    const [low, high] = [target.layer, source.layer].sort((a, b) => a - b) as [number, number];
    const under = arcs.filter((arc) => arc.low <= high && low <= arc.high);
    const level = Math.max(0, ...under.map((arc) => arc.level + 1));
    arcs.push({ low, high, level });
    const row = rowOf(edge.source);
    const tops = graph.nodes
      .map((node) => at(node.stage))
      .filter((node) => node.layer >= low && node.layer <= high)
      .filter((node) => Math.floor(node.layer / wrap.columns) === row)
      .map((node) => node.position.y);
    const top = Math.min(...tops) - ARC_LIFT - level * ARC_STACK;
    paths.set(key, arcPath(start, handlesOf(target.position, size).loopIn, top));
  }
  return paths;
}

/** Lay the graph out with nodes of `size`, wrapped to fit `available` pixels across (one row when unknown). */
export function layoutGraph(graph: Graph, size: Size, available?: number): Placed {
  const { centers, points, height } = layered(graph, size);
  const step = size.width + RANK_GAP;
  const left = Math.min(...[...centers.values()].map((center) => center.x)) - size.width / 2;
  const layerOf = (center: Point) => Math.round((center.x - size.width / 2 - left) / step);
  const layers = Math.max(...[...centers.values()].map(layerOf)) + 1;
  const pitch = height + ROW_GAP;
  const wrap = { columns: columnsFor(layers, step, pitch, available), pitch, step };
  const placed = new Map<string, { position: Point; layer: number }>();
  for (const [stage, center] of centers) {
    const layer = layerOf(center);
    const corner = { x: center.x - size.width / 2 - left, y: center.y - size.height / 2 };
    placed.set(stage, { position: wrapPoint(corner, layer, wrap), layer });
  }
  const at = (stage: string) => placed.get(stage) ?? { position: { x: 0, y: 0 }, layer: 0 };
  const shifted = (edge: GraphEdge) =>
    points(edge).map((point) => ({ x: point.x - left, y: point.y }));
  const rows = Math.ceil(layers / wrap.columns);
  return {
    positions: new Map([...placed].map(([stage, { position }]) => [stage, position])),
    paths: edgePaths(graph, size, wrap, at, shifted),
    width: Math.min(layers, wrap.columns) * step - RANK_GAP,
    height: rows * pitch - ROW_GAP,
  };
}
