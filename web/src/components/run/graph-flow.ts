import { MarkerType, Position, type Edge, type NodeHandle } from "@xyflow/react";

import type { ChipNode, FailureNode } from "@/components/run/graph-chips";
import type { StageData, StageNode } from "@/components/run/graph-parts";
import type { Box } from "@/lib/graph-grid";
import type { Placed } from "@/lib/graph-layout";
import type { GraphEdge } from "@/lib/graph-moves";
import type { Graph, GraphNode } from "@/lib/run-graph";

// The run graph as React Flow draws it: its nodes and edges, from the model and the layout, and what is brought out of
// them now (`hot`: a chip's id, or a failed stage's way back's).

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
  hot: string | undefined;
  pressed: string | undefined;
  onHover: (id: string | undefined) => void;
  onPress: (id: string) => void;
}

const FAILURE_SIZE = { width: 84, height: 16 }; // "Failed 100%"
const UNTAKEN = "var(--graph-untaken)";
const TAKEN = "var(--graph-taken)";

function styleOf({ route, count }: GraphEdge, hot: boolean, ran: boolean) {
  if (route === "next") return { stroke: count ? TAKEN : UNTAKEN, strokeWidth: count ? 2.4 : 2 };
  return { stroke: ran ? TAKEN : UNTAKEN, strokeWidth: hot || route === "jump" ? 2.4 : 1.4 };
}

/** Into a chip: an arrow once taken, a dashed line with no head until then. */
function stemStyle(taken: boolean, run: boolean) {
  if (!taken) return { stroke: UNTAKEN, strokeWidth: 1.4, strokeDasharray: "4 4" };
  return { stroke: run ? TAKEN : UNTAKEN, strokeWidth: 1.4 };
}

const BETWEEN = {
  next: "to",
  stem: "to",
  jump: "straight to",
  loop: "loops back to",
  back: "back to",
} as const;

/** Whether the way back is the one brought out: its own label's, or its chip's. */
const isHot = ({ id, source, route }: GraphEdge, hot: string | undefined) =>
  hot !== undefined && route !== "next" && route !== "stem" && (hot === id || hot === source);

/** The nodes that ran again because of what is brought out. */
function ranAgain(graph: Graph, hot: string | undefined): ReadonlySet<string> {
  return new Set(graph.edges.filter((edge) => isHot(edge, hot)).flatMap((edge) => edge.again));
}

const labels = (graph: Graph) => new Map(graph.nodes.map((node) => [node.id, node.label]));

/** An alternative step's share is that of the edge to it from the stage it hangs under. */
const shareOf = ({ stage, under = "" }: GraphNode, options: FlowOptions) =>
  options.shares?.get(`${under}->${stage}`);

export function flowEdges(graph: Graph, placed: Placed, options: FlowOptions): Edge[] {
  const label = labels(graph);
  const taken = new Set(
    graph.nodes
      .filter((node) => (options.run ? node.attempts.length > 0 : shareOf(node, options)))
      .map((node) => node.id),
  );
  const untakenStem = ({ route, target }: GraphEdge) => route === "stem" && !taken.has(target);
  // without a run, a chip's way back shows only when brought out; a failed stage's always does, beside its label
  return graph.edges
    .filter((edge) => options.run || edge.route !== "back" || isHot(edge, options.hot))
    // chips under one stage share their stem's way down: a taken one is drawn over the dashed ones
    .sort((a, b) => Number(untakenStem(b)) - Number(untakenStem(a)))
    .map((edge) => {
      const hot = isHot(edge, options.hot);
      const style =
        edge.route === "stem"
          ? stemStyle(taken.has(edge.target), options.run)
          : styleOf(edge, hot, options.run || hot);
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
        ...(edge.count > 0 && { className: "taken" }),
        style,
        ...(!untakenStem(edge) && { markerEnd: arrow }),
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

function linked(link: StageLink | undefined, stage: string) {
  if (link?.picked === stage) return "selected";
  return link?.highlighted === stage ? "highlighted" : undefined;
}

function stageData(graph: Graph, node: GraphNode, again: boolean, options: FlowOptions): StageData {
  const { link, onHover } = options;
  return {
    node,
    lines: options.annotations?.[node.stage] ?? [],
    clickable: options.run ? options.selectable && node.attempts.length > 0 : Boolean(link),
    selected: options.selected === node.id,
    cursor: node.id === graph.cursor,
    again,
    linked: linked(link, node.stage),
    onHover:
      link || node.under !== undefined
        ? (hovered) => {
            link?.onHover(hovered ? node.stage : null);
            if (node.under !== undefined) onHover(hovered ? node.id : undefined);
          }
        : undefined,
  };
}

/** "Failed ×2" beside each failed stage's way back, or its share. */
function failureNodes(graph: Graph, placed: Placed, options: FlowOptions): FailureNode[] {
  const label = labels(graph);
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
      { id: `failure:${edge.id}`, type: "failure" as const, position, ...FAILURE_SIZE, data },
    ];
  });
}

export function flowNodes(graph: Graph, placed: Placed, options: FlowOptions): FlowNode[] {
  const label = labels(graph);
  const again = ranAgain(graph, options.hot);
  const nodes = graph.nodes.flatMap((node): FlowNode[] => {
    const box = placed.boxes.get(node.id);
    if (!box) return [];
    const { x, y, width, height } = box;
    const at = { id: node.id, position: { x, y }, width, height, handles: handles(box) };
    const data = stageData(graph, node, again.has(node.id), options);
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
