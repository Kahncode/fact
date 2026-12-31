import { MarkerType, Position, type Edge, type NodeHandle } from "@xyflow/react";

import type { ChipNode, FailureNode } from "@/components/run/graph-chips";
import type { StageData, StageNode } from "@/components/run/graph-parts";
import type { Box } from "@/lib/graph-grid";
import type { Placed } from "@/lib/graph-layout";
import type { GraphEdge } from "@/lib/graph-moves";
import type { Graph, GraphNode } from "@/lib/run-graph";
import { cn } from "@/lib/utils";

// The run graph as React Flow draws it: its nodes and edges, from the model and the layout, and what is brought out of
// them now: a node's links and the nodes at their other ends, or a link and its two ends.

export type FlowNode = StageNode | ChipNode | FailureNode;

/** How a workflow's graph is linked to another view of its stages (Insights' stage table), by stage id. */
export interface StageLink {
  highlighted: string | null;
  picked: string | null;
  onHover: (stage: string | null) => void;
  onPick: (stage: string) => void;
}

export interface FlowOptions {
  /** Drawn with a run: its ways back always show. */
  run: boolean;
  /** The node of the step whose panel is open. */
  selected: string | undefined;
  selectable: boolean;
  annotations: Readonly<Record<string, readonly string[]>> | undefined;
  link: StageLink | undefined;
  /** Insights: each way's share, by its edge (`@/lib/edge-labels`). */
  shares: ReadonlyMap<string, string> | undefined;
  /** The node or edge pointed at: its links and their ends stay as they are, the links thicker, and the rest fades. */
  hovered: string | undefined;
  /** The one selected or pressed: its links alone are brought out. */
  kept: string | undefined;
  pressed: string | undefined;
  onHover: (id: string | undefined) => void;
  onPress: (id: string) => void;
}

const FAILURE_SIZE = { width: 84, height: 16 }; // "Failed 100%"
const UNTAKEN = "var(--graph-untaken)";
const TAKEN = "var(--graph-taken)";

const FADE = "transition-opacity duration-150";
const FADED = `${FADE} opacity-30`;
// React Flow turns the pointer off on an edge that is neither selectable nor clickable
const POINTABLE = "pointer-events-[visibleStroke]!";

/** One weight for every edge, more when brought out. An edge into a chip not taken is dashed, with no arrow head. */
function styleOf(taken: boolean, dashed: boolean, hot: boolean) {
  return {
    stroke: taken ? TAKEN : UNTAKEN,
    strokeWidth: hot ? 3.2 : 2,
    ...(dashed && { strokeDasharray: "4 4" }),
  };
}

const BETWEEN = {
  next: "to",
  stem: "to",
  jump: "straight to",
  loop: "loops back to",
  back: "back to",
} as const;

const labels = (graph: Graph) => new Map(graph.nodes.map((node) => [node.id, node.label]));

/** An alternative step's share is that of the edge to it from the stage it hangs under. */
const shareOf = ({ stage, under = "" }: GraphNode, options: FlowOptions) =>
  options.shares?.get(`${under}->${stage}`);

/** The chips the run did not take, or on Insights no run took. */
const untakenChips = (graph: Graph, options: FlowOptions): ReadonlySet<string> =>
  new Set(
    graph.nodes
      .filter((node) => node.under !== undefined)
      .filter((node) => (options.run ? node.attempts.length === 0 : !shareOf(node, options)))
      .map((node) => node.id),
  );

/** The edges `at` brings out: itself, or a node's links but those with a chip not taken. */
function broughtOut(graph: Graph, at: string | undefined, options: FlowOptions): GraphEdge[] {
  const untaken = untakenChips(graph, options);
  return graph.edges.filter(
    ({ id, source, target }) =>
      id === at ||
      (source === at && !untaken.has(target)) ||
      (target === at && !untaken.has(source)),
  );
}

/** What fades while something is pointed at: every node and edge but it, its links and their ends. */
function fading(graph: Graph, options: FlowOptions): (id: string) => boolean {
  const { hovered } = options;
  if (hovered === undefined) return () => false;
  const out = broughtOut(graph, hovered, options);
  const kept = new Set([hovered, ...out.flatMap(({ id, source, target }) => [id, source, target])]);
  return (id) => !kept.has(id);
}

export function flowEdges(graph: Graph, placed: Placed, options: FlowOptions): Edge[] {
  const label = labels(graph);
  const untaken = untakenChips(graph, options);
  const fades = fading(graph, options);
  const untakenStem = ({ route, target }: GraphEdge) => route === "stem" && untaken.has(target);
  const out = new Set(
    [options.hovered, options.kept].flatMap((at) => broughtOut(graph, at, options)),
  );
  // without a run, a chip's way back shows only when brought out; a failed stage's always does, beside its label
  return graph.edges
    .filter((edge) => options.run || edge.route !== "back" || out.has(edge))
    // chips under one stage share their stem's way down: a taken one is drawn over the dashed ones
    .sort((a, b) => Number(untakenStem(b)) - Number(untakenStem(a)))
    .map((edge) => {
      const hot = out.has(edge);
      const dashed = untakenStem(edge);
      const went = edge.route === "next" ? edge.count > 0 : !dashed;
      // without a run nothing is green but what is brought out
      const style = styleOf(options.run ? went : hot, dashed, hot);
      const arrow = {
        type: MarkerType.ArrowClosed,
        color: style.stroke,
        width: 20,
        height: 20,
        markerUnits: "userSpaceOnUse",
      };
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        sourceHandle: "out",
        targetHandle: "in",
        type: edge.route === "loop" ? "loop" : "routed",
        data: { path: placed.paths.get(edge.id) },
        className: cn(edge.count > 0 && "taken", POINTABLE, fades(edge.id) ? FADED : FADE),
        style,
        ...(!dashed && { markerEnd: arrow }),
        focusable: false,
        ariaLabel: `${label.get(edge.source) ?? edge.source} ${BETWEEN[edge.route]} ${label.get(edge.target) ?? edge.target}`,
      };
    });
}

function handles({ width, height }: Box): NodeHandle[] {
  return [
    { id: "in", type: "target", position: Position.Left, x: 0, y: height / 2 },
    { id: "out", type: "source", position: Position.Right, x: width, y: height / 2 },
  ];
}

function stageData(graph: Graph, node: GraphNode, options: FlowOptions): StageData {
  const { link, onHover } = options;
  return {
    node,
    lines: options.annotations?.[node.stage] ?? [],
    clickable: options.run ? options.selectable && node.attempts.length > 0 : Boolean(link),
    selected: options.selected === node.id,
    cursor: node.id === graph.cursor,
    linked: link?.picked === node.stage,
    onHover: (hovered) => {
      link?.onHover(hovered ? node.stage : null);
      onHover(hovered ? node.id : undefined);
    },
  };
}

/** "Failed ×2" beside each failed stage's way back, or its share. */
function failureNodes(graph: Graph, placed: Placed, options: FlowOptions): FailureNode[] {
  const label = labels(graph);
  const fades = fading(graph, options);
  return graph.edges.flatMap((edge) => {
    const position = placed.failures.get(edge.id);
    if (!position) return [];
    const count = options.run ? `×${String(edge.count)}` : options.shares?.get(edge.id);
    const data = {
      count,
      from: label.get(edge.source) ?? edge.source,
      to: label.get(edge.target) ?? edge.target,
      pressed: options.pressed === edge.id,
      onHover: (hovered: boolean) => {
        options.onHover(hovered ? edge.id : undefined);
      },
      onPress: () => {
        options.onPress(edge.id);
      },
    };
    return [
      {
        id: `failure:${edge.id}`,
        type: "failure" as const,
        position,
        ...FAILURE_SIZE,
        className: fades(edge.id) ? FADED : FADE,
        data,
      },
    ];
  });
}

export function flowNodes(graph: Graph, placed: Placed, options: FlowOptions): FlowNode[] {
  const label = labels(graph);
  const fades = fading(graph, options);
  const nodes = graph.nodes.flatMap((node): FlowNode[] => {
    const box = placed.boxes.get(node.id);
    if (!box) return [];
    const { x, y, width, height } = box;
    const className = fades(node.id) ? FADED : FADE;
    const at = { id: node.id, position: { x, y }, width, height, handles: handles(box), className };
    const data = stageData(graph, node, options);
    if (node.under === undefined) return [{ ...at, type: "stage", data }];
    const runs = node.attempts.length;
    const count = options.run
      ? runs > 0
        ? `×${String(runs)}`
        : undefined
      : shareOf(node, options);
    const backTo = node.backTo === undefined ? undefined : label.get(node.backTo);
    // a chip has no room for a stage's lines of numbers: its panel and the table have them
    return [{ ...at, type: "chip", data: { ...data, lines: [], backTo, count } }];
  });
  return [...nodes, ...failureNodes(graph, placed, options)];
}
