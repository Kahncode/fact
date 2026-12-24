import "@xyflow/react/dist/base.css";

import { MarkerType, Position, ReactFlow, type Edge, type NodeHandle } from "@xyflow/react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Viewport } from "@/components/run/graph-viewport";
import {
  GraphBackground,
  PathEdge,
  StageNodeView,
  type StageNode,
} from "@/components/run/graph-parts";
import { Empty } from "@/components/states";
import { layoutGraph, type Placed, type Size } from "@/lib/graph-layout";
import { useElementWidth } from "@/lib/use-element-width";
import { buildGraph, type Graph } from "@/lib/run-graph";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

// The run graph (docs/spec/ui-runs.md, Run graph) on a pan and zoom canvas, like a map: drag to pan,
// wheel to zoom, no scrollbars. It opens at zoom 1 centered on the run's cursor (the stage running or waiting, else the
// one that ran last) and, while following (the follow button pressed), pans (never zooms) to keep the cursor centered
// as the run moves. Panning or zooming by hand stops following, and while the pointer is over the canvas the view stays
// still; the follow button turns it back on. The edges the run took are drawn in the accent color. Without a run
// (Insights) the nodes carry no status; Insights gives each node lines of numbers instead (`annotations`) and links
// them to its stage table: the stage it points at (`highlighted`) and the one it picked (`picked`) are marked in sage,
// and a node reports the pointer or focus over it (`onHover`) and a click on it (`onPick`).

const SIZE = { width: 176, height: 64 };
const ANNOTATED_SIZE = { width: 216, height: 84 }; // room for a line such as "10 attempts · 100% failed"
const LIMITED_SIZE = { width: 216, height: 84 }; // room for what a limit did to a stage, on two lines
const NODE_TYPES = { stage: StageNodeView };
const EDGE_TYPES = { routed: PathEdge, loop: PathEdge }; // one drawing; `loop` names the back edges
const MAX_HEIGHT = 560;
const UNTAKEN = { stroke: "var(--graph-untaken)", strokeWidth: 1.25, strokeDasharray: "5 4" };
const TAKEN = { stroke: "var(--graph-taken)", strokeWidth: 2.4 };

function handles(width: number, height: number): NodeHandle[] {
  return [
    { id: "in", type: "target", position: Position.Left, x: 0, y: height / 2 },
    { id: "out", type: "source", position: Position.Right, x: width, y: height / 2 },
    { id: "loop-in", type: "target", position: Position.Top, x: width * 0.35, y: 0 },
    { id: "loop-out", type: "source", position: Position.Top, x: width * 0.65, y: 0 },
  ];
}

function flowEdges(graph: Graph, placed: Placed): Edge[] {
  const label = (stage: string) => graph.nodes.find((node) => node.stage === stage)?.label ?? stage;
  return graph.edges.map((edge) => {
    const key = `${edge.source}->${edge.target}`;
    const style = edge.taken ? TAKEN : UNTAKEN;
    return {
      id: key,
      source: edge.source,
      target: edge.target,
      sourceHandle: edge.back ? "loop-out" : "out",
      targetHandle: edge.back ? "loop-in" : "in",
      type: edge.back ? "loop" : "routed",
      data: { path: placed.paths.get(key) },
      ...(edge.taken && { className: "taken" }),
      style,
      markerEnd: { type: MarkerType.ArrowClosed, color: style.stroke, width: 16, height: 16 },
      focusable: false,
      ariaLabel: edge.back
        ? `${label(edge.source)} loops back to ${label(edge.target)}`
        : `${label(edge.source)} to ${label(edge.target)}`,
    };
  });
}

interface Options {
  run: Pick<Run, "steps" | "status"> | undefined;
  selected: Step | undefined;
  onSelect: ((step: Step) => void) | undefined;
  annotations: Readonly<Record<string, readonly string[]>> | undefined;
  link: StageLink | undefined;
}

/** How a workflow's graph is linked to another view of its stages (Insights' stage table), by stage id. */
export interface StageLink {
  highlighted: string | null;
  picked: string | null;
  onHover: (stage: string | null) => void;
  onPick: (stage: string) => void;
}

function linked(link: StageLink | undefined, stage: string) {
  if (link?.picked === stage) return "selected";
  return link?.highlighted === stage ? "highlighted" : undefined;
}

function flowNodes(graph: Graph, placed: Placed, size: Size, options: Options): StageNode[] {
  const nodeHandles = handles(size.width, size.height);
  return graph.nodes.map((node) => ({
    id: node.stage,
    type: "stage",
    position: placed.positions.get(node.stage) ?? { x: 0, y: 0 },
    ...size,
    handles: nodeHandles,
    data: {
      node,
      lines: options.annotations?.[node.stage] ?? [],
      clickable: options.run
        ? Boolean(options.onSelect && node.attempts.length > 0)
        : Boolean(options.link),
      selected: options.selected?.stage_id === node.stage,
      cursor: node.stage === graph.cursor,
      linked: linked(options.link, node.stage),
      onHover:
        options.link &&
        ((hovered: boolean) => {
          options.link?.onHover(hovered ? node.stage : null);
        }),
    },
  }));
}

/**
 * Where the view centers on a stage: on it, but across on the graph's middle while the rows fit the canvas (they are
 * wrapped to), so following the run or picking a stage only moves the view between rows.
 */
function centerOn(placed: Placed, size: Size, available: number, stage: string | undefined) {
  const at = stage ? placed.positions.get(stage) : undefined;
  if (!at) return undefined;
  const x = placed.width <= available ? placed.width / 2 : at.x + size.width / 2;
  return { x, y: at.y + size.height / 2 };
}

/** Where the view centers: a run's cursor stage, or the workflow alone's middle (Insights). */
function viewCenter(
  graph: Graph,
  placed: Placed,
  size: Size,
  available: number,
  followsRun: boolean,
) {
  if (!followsRun) return { x: placed.width / 2, y: placed.height / 2 };
  return centerOn(placed, size, available, graph.cursor);
}

const MARGIN = 32; // around the graph, inside the canvas

function Canvas({ graph, size, options }: { graph: Graph; size: Size; options: Options }) {
  const [follow, setFollow] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [ref, available] = useElementWidth();
  const inner = available - 2 * MARGIN;
  const placed = layoutGraph(graph, size, available > 0 ? inner : undefined);
  const height = Math.min(Math.max(placed.height + 2 * MARGIN + 56, 200), MAX_HEIGHT);
  return (
    <section
      ref={ref}
      aria-label={options.annotations ? "Workflow graph" : "Run graph"}
      onPointerEnter={() => {
        setHovered(true);
      }}
      onPointerLeave={() => {
        setHovered(false);
      }}
      style={{ height: `${String(height)}px` }}
      className={cn(CARD, "overflow-hidden")}
    >
      <ReactFlow
        nodes={flowNodes(graph, placed, size, options)}
        edges={flowEdges(graph, placed)}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        defaultViewport={{ x: MARGIN, y: MARGIN + 56, zoom: 1 }}
        minZoom={0.3}
        maxZoom={1.75}
        onMoveStart={(event) => {
          if (event) setFollow(false); // moved by hand: stop following
        }}
        onNodeClick={(_, clicked) => {
          if (!options.run) {
            options.link?.onPick(clicked.id);
            return;
          }
          const latest = clicked.data.node.attempts.at(-1);
          if (clicked.data.clickable && latest) options.onSelect?.(latest);
        }}
        nodesDraggable={false}
        nodesFocusable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        zoomOnDoubleClick={false}
        forceColorMode="light"
      >
        <GraphBackground />
        <Viewport
          cursor={viewCenter(graph, placed, size, inner, Boolean(options.run))}
          focus={centerOn(placed, size, inner, options.selected?.stage_id)}
          follow={follow}
          still={hovered}
          onFollow={setFollow}
          followable={Boolean(options.run)}
        />
      </ReactFlow>
    </section>
  );
}

export function RunGraph({
  manifest,
  run,
  now,
  selected,
  onSelect,
  annotations,
  link,
}: {
  manifest: readonly Stage[] | null | undefined;
  /** The run whose steps give each node its status; leave it out to draw the workflow alone (Insights). */
  run?: Pick<Run, "steps" | "status"> | undefined;
  now: Date;
  /** The selected step's stage is outlined. */
  selected?: Step | undefined;
  onSelect?: (step: Step) => void;
  /** Lines of numbers shown on each stage's node, by stage id (Insights). */
  annotations?: Readonly<Record<string, readonly string[]>> | undefined;
  /** Links the workflow alone's nodes to another view of its stages (Insights). */
  link?: StageLink | undefined;
}) {
  const graph = buildGraph(
    manifest,
    run && { steps: run.steps, finished: run.status === "finished" },
    now,
  );
  if (graph.nodes.length === 0) {
    return <Empty title="No stages recorded" sketch="boat" size="small" />;
  }
  const limited = graph.nodes.some((node) => node.limitNote !== undefined);
  const size = annotations ? ANNOTATED_SIZE : limited ? LIMITED_SIZE : SIZE;
  return (
    <Canvas graph={graph} size={size} options={{ run, selected, onSelect, annotations, link }} />
  );
}
