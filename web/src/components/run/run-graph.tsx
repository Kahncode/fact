import "@xyflow/react/dist/base.css";

import { MarkerType, Position, ReactFlow, type Edge, type NodeHandle } from "@xyflow/react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Viewport } from "@/components/run/graph-viewport";
import {
  BoxNodeView,
  GraphBackground,
  NoteNodeView,
  PathEdge,
  StageNodeView,
  type BoxNode,
  type NoteNode,
  type StageNode,
} from "@/components/run/graph-parts";
import { Empty } from "@/components/states";
import type { Size } from "@/lib/graph-grid";
import { layoutGraph, type Placed } from "@/lib/graph-layout";
import { ABOVE, canvasHeight, centerOn, MARGIN, viewCenter } from "@/lib/graph-view";
import { edgeShares, type EdgeRuns } from "@/lib/edge-labels";
import { useElementWidth } from "@/lib/use-element-width";
import { ownerOf } from "@/lib/folded-steps";
import { buildGraph, type Graph, type GraphEdge } from "@/lib/run-graph";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

// The run graph (docs/spec/ui-runs.md, Run graph) on a pan and zoom canvas, like a map: drag to pan,
// wheel to zoom, no scrollbars. It opens at zoom 1 centered on the run's cursor (the stage running or waiting, else the
// one that ran last) and, while following (the follow button pressed), pans (never zooms) to keep the cursor centered
// as the run moves. Panning or zooming by hand stops following, and while the pointer is over the canvas the view stays
// still; the follow button turns it back on. The edges the run took are drawn in the accent color. Its layout is the
// workflow's shape's alone (`layoutGraph`), so it does not move while a run goes. Without a run
// (Insights) the nodes carry no status; Insights gives each node lines of numbers instead (`annotations`) and links
// them to its stage table: the stage it points at (`highlighted`) and the one it picked (`picked`) are marked in sage,
// and a node reports the pointer or focus over it (`onHover`) and a click on it (`onPick`). Insights also labels its
// edges with the share of runs that took them (`counts`). `moves` are those only runs know, drawn like the rest.

const SIZE = { width: 176, height: 64 };
const ANNOTATED_SIZE = { width: 216, height: 84 }; // room for a line such as "10 attempts · 100% failed"
const LIMIT_LINES = 20; // how much a node grows down for what a limit did to its stage, on two lines
const NODE_TYPES = { stage: StageNodeView, box: BoxNodeView, note: NoteNodeView };
const EDGE_TYPES = { routed: PathEdge, loop: PathEdge }; // one drawing; `loop` names the failure loops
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

function edgeLabel(edge: GraphEdge, label: (stage: string) => string): string {
  const between = {
    next: "to",
    leave: "to",
    return: "back to",
    loop: "loops back to",
    ask: "asks:",
    answer: "to",
    move: "to",
  } as const;
  return `${label(edge.source)} ${between[edge.route]} ${label(edge.target)}`;
}

function flowEdges(graph: Graph, placed: Placed, counts: EdgeCounts | undefined): Edge[] {
  const shares = counts && edgeShares(graph.edges, counts.edges, counts.runs);
  const label = (stage: string) => graph.nodes.find((node) => node.stage === stage)?.label ?? stage;
  // the edges taken last, over the others
  const edges = [...graph.edges].sort((a, b) => Number(a.taken) - Number(b.taken));
  return edges.map((edge) => {
    const key = `${edge.source}->${edge.target}`;
    const style = edge.taken ? TAKEN : UNTAKEN;
    const loop = edge.route === "loop";
    const share = shares?.get(key);
    return {
      id: key,
      source: edge.source,
      target: edge.target,
      sourceHandle: loop ? "loop-out" : "out",
      targetHandle: loop ? "loop-in" : "in",
      type: loop ? "loop" : "routed",
      data: { path: placed.paths.get(key), share },
      ...(edge.taken && { className: "taken" }),
      style,
      markerEnd: { type: MarkerType.ArrowClosed, color: style.stroke, width: 16, height: 16 },
      focusable: false,
      ariaLabel: [edgeLabel(edge, label), share].filter(Boolean).join(", "),
    };
  });
}

/** How many runs of the drawn version the window holds, and how many went along each edge. */
export interface EdgeCounts {
  runs: number;
  edges: readonly EdgeRuns[];
}

interface Options {
  counts: EdgeCounts | undefined;
  run: Pick<Run, "steps" | "status"> | undefined;
  /** The stage whose panel is open. */
  selected: string | undefined;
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

/** The box and the notes: beside the stages, never clicked or focused. */
function besides(placed: Placed): (BoxNode | NoteNode)[] {
  const still = { selectable: false, focusable: false, zIndex: -1 };
  const notes = placed.notes.map(({ stage, text, x, y }) => ({
    id: `note:${stage}`,
    type: "note" as const,
    position: { x, y },
    data: { text },
    ...still,
  }));
  if (!placed.box) return notes;
  const { x, y, width, height } = placed.box;
  return [
    {
      id: "box:any-agent-step",
      type: "box",
      position: { x, y },
      width,
      height,
      data: {},
      ...still,
    },
    ...notes,
  ];
}

function stageNodes(graph: Graph, placed: Placed, size: Size, options: Options): StageNode[] {
  const nodeHandles = handles(size.width, size.height);
  return graph.nodes.map((node) => ({
    id: node.stage,
    type: "stage",
    position: placed.positions.get(node.stage) ?? { x: 0, y: 0 },
    width: size.width,
    height: size.height + (node.limitNote === undefined ? 0 : LIMIT_LINES),
    handles: nodeHandles,
    data: {
      node,
      lines: options.annotations?.[node.stage] ?? [],
      clickable: options.run
        ? Boolean(options.onSelect && node.attempts.length > 0)
        : Boolean(options.link),
      selected: options.selected === node.stage,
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

function Canvas({ graph, size, options }: { graph: Graph; size: Size; options: Options }) {
  const [follow, setFollow] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [ref, available] = useElementWidth();
  const inner = available - 2 * MARGIN;
  const taller = new Map(
    graph.nodes.filter((node) => node.limitNote).map((node) => [node.stage, LIMIT_LINES]),
  );
  const placed = layoutGraph(graph, size, available > 0 ? inner : undefined, taller);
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
      style={{ height: `${String(canvasHeight(placed))}px` }}
      className={cn(CARD, "overflow-hidden")}
    >
      <ReactFlow
        nodes={[...besides(placed), ...stageNodes(graph, placed, size, options)]}
        edges={flowEdges(graph, placed, options.counts)}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        defaultViewport={{ x: MARGIN, y: MARGIN + ABOVE, zoom: 1 }}
        minZoom={0.3}
        maxZoom={1.75}
        onMoveStart={(event) => {
          if (event) setFollow(false); // moved by hand: stop following
        }}
        onNodeClick={(_, clicked) => {
          if (clicked.type !== "stage") return;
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
          cursor={viewCenter(placed, size, inner, options.run && graph)}
          focus={centerOn(placed, size, inner, options.selected)}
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
  moves,
  counts,
  run,
  now,
  selected,
  onSelect,
  annotations,
  link,
}: {
  manifest: readonly Stage[] | null | undefined;
  /** The moves the version's runs made, drawn also where the declarations have none. */
  moves?: readonly Schemas["StageMove"][] | undefined;
  /** The counts each edge's share is from (Insights). */
  counts?: EdgeCounts | undefined;
  /** The run whose steps give each node its status; leave it out to draw the workflow alone (Insights). */
  run?: Pick<Run, "steps" | "status"> | undefined;
  now: Date;
  /** The node of the selected step is outlined: its stage's, or for a folded step the one it follows. */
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
    moves,
  );
  if (graph.nodes.length === 0) {
    return <Empty title="No stages recorded" sketch="boat" size="small" />;
  }
  const owner =
    selected && ownerOf({ steps: run?.steps ?? [], manifest: [...(manifest ?? [])] }, selected);
  return (
    <Canvas
      graph={graph}
      size={annotations ? ANNOTATED_SIZE : SIZE}
      options={{ run, selected: owner?.stage_id, onSelect, annotations, link, counts }}
    />
  );
}
