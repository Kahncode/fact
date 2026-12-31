import "@xyflow/react/dist/base.css";

import { ReactFlow } from "@xyflow/react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { ChipNodeView, FailureNodeView } from "@/components/run/graph-chips";
import { flowEdges, flowNodes, type StageLink } from "@/components/run/graph-flow";
import { GraphBackground, PathEdge, StageNodeView } from "@/components/run/graph-parts";
import { Viewport } from "@/components/run/graph-viewport";
import { Empty } from "@/components/states";
import { CARD } from "@/components/ui/surface";
import { edgeShares, type EdgeRuns } from "@/lib/edge-labels";
import { ownerOf } from "@/lib/folded-steps";
import type { Size } from "@/lib/graph-grid";
import { layoutGraph } from "@/lib/graph-layout";
import { ABOVE, canvasHeight, centerOn, MARGIN, viewCenter } from "@/lib/graph-view";
import { buildGraph, type Graph } from "@/lib/run-graph";
import { useElementWidth } from "@/lib/use-element-width";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

// The run graph (docs/spec/ui-runs.md, Run graph) on a pan and zoom canvas, like a map: drag to pan,
// wheel to zoom, no scrollbars. It opens at zoom 1 centered on the run's cursor (the stage running, waiting or paused, else the
// one that ran last) and, while following (the follow button pressed), pans (never zooms) to keep the cursor centered
// as the run moves. Panning or zooming by hand stops following, and while the pointer is over the canvas the view stays
// still; the follow button turns it back on. The main path is drawn in the accent color as far as the run went, with a
// arrow for each way back it took; pointing at a node or an edge brings out its links and their ends and fades the rest,
// and a selected node's links stay brought out. Without a run (Insights) the nodes carry no status; Insights gives each node lines of
// numbers instead (`annotations`), each way off the main path the share of runs that took it (`counts`), and links the
// nodes to its stage table: the stage it points at (`highlighted`) is as if pointed at here, the one it picked (`picked`) is marked in sage,
// and a node reports the pointer or focus over it (`onHover`) and a click on it (`onPick`).

const SIZE = { width: 192, height: 64 }; // five to a row of a page 1280 px wide
const ANNOTATED_SIZE = { width: 216, height: 84 }; // room for a line such as "10 attempts · 100% failed"
const LIMIT_LINES = 20; // how much a node grows down for what a limit did to its stage, on two lines
const NODE_TYPES = { stage: StageNodeView, chip: ChipNodeView, failure: FailureNodeView };
const EDGE_TYPES = { routed: PathEdge, loop: PathEdge }; // one drawing; `loop` names the failure loops

interface Options {
  counts: readonly EdgeRuns[] | undefined;
  run: Pick<Run, "steps" | "status" | "outcome"> | undefined;
  /** The node of the step whose panel is open. */
  selected: string | undefined;
  onSelect: ((step: Step) => void) | undefined;
  annotations: Readonly<Record<string, readonly string[]>> | undefined;
  link: StageLink | undefined;
}

function Canvas({ graph, size, options }: { graph: Graph; size: Size; options: Options }) {
  const [follow, setFollow] = useState(true);
  const [still, setStill] = useState(false);
  const [hovered, setHovered] = useState<string>();
  const [pressed, setPressed] = useState<string>();
  const [ref, available] = useElementWidth();
  const inner = available - 2 * MARGIN;
  const taller = new Map(
    graph.nodes
      .filter((node) => node.limitNote && !node.under)
      .map((node) => [node.id, LIMIT_LINES]),
  );
  const placed = layoutGraph(graph, size, available > 0 ? inner : undefined, taller);
  const { run, link, annotations, counts, selected } = options;
  const nodeOf = (stage: string | null | undefined) =>
    stage ? graph.nodes.find((node) => node.stage === stage)?.id : undefined;
  const flow = {
    run: Boolean(run),
    selected,
    selectable: Boolean(options.onSelect),
    annotations,
    link,
    shares: counts && edgeShares(counts),
    hovered: hovered ?? nodeOf(link?.highlighted),
    kept: pressed ?? nodeOf(link?.picked) ?? selected,
    pressed,
    onHover: setHovered,
    onPress: (id: string) => {
      setPressed(pressed === id ? undefined : id);
    },
  };
  return (
    <section
      ref={ref}
      aria-label={annotations ? "Workflow graph" : "Run graph"}
      onPointerEnter={() => {
        setStill(true);
      }}
      onPointerLeave={() => {
        setStill(false);
      }}
      style={{ height: `${String(canvasHeight(placed))}px` }}
      className={cn(CARD, "overflow-hidden")}
    >
      <ReactFlow
        nodes={flowNodes(graph, placed, flow)}
        edges={flowEdges(graph, placed, flow)}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        defaultViewport={{ x: MARGIN, y: MARGIN + ABOVE, zoom: 1 }}
        minZoom={0.3}
        maxZoom={1.75}
        onMoveStart={(event) => {
          if (event) setFollow(false); // moved by hand: stop following
        }}
        onNodeClick={(_, clicked) => {
          if (clicked.type === "failure") return;
          if (!run) {
            link?.onPick(clicked.data.node.stage);
            return;
          }
          const latest = clicked.data.node.attempts.at(-1);
          if (clicked.data.clickable && latest) options.onSelect?.(latest);
        }}
        onEdgeMouseEnter={(_, edge) => {
          setHovered(edge.id);
        }}
        onEdgeMouseLeave={() => {
          setHovered(undefined);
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
          cursor={viewCenter(placed, inner, run && graph)}
          focus={centerOn(placed, inner, selected)}
          follow={follow}
          still={still}
          onFollow={setFollow}
          followable={Boolean(run)}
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
  /** The moves the version's runs made, which the declarations may not have. */
  moves?: readonly Schemas["StageMove"][] | undefined;
  /** How many runs went along each edge, which each way's share is from (Insights). */
  counts?: readonly EdgeRuns[] | undefined;
  /** The run whose steps give each node its status; leave it out to draw the workflow alone (Insights). */
  run?: Pick<Run, "steps" | "status" | "outcome" | "end" | "paused"> | undefined;
  now: Date;
  /** The node of the selected step is outlined, a folded step's being the one it follows. */
  selected?: Step | undefined;
  onSelect?: (step: Step) => void;
  /** Lines of numbers shown on each stage's node, by stage id (Insights). */
  annotations?: Readonly<Record<string, readonly string[]>> | undefined;
  /** Links the workflow alone's nodes to another view of its stages (Insights). */
  link?: StageLink | undefined;
}) {
  const graph = buildGraph(
    manifest,
    run && {
      steps: run.steps,
      end: run.end ?? null,
      paused: run.paused ?? null,
      finished: run.status === "finished",
    },
    now,
    moves,
  );
  if (graph.nodes.length === 0) {
    return <Empty title="No stages recorded" sketch="boat" size="small" />;
  }
  const owner =
    selected &&
    ownerOf(
      {
        steps: run?.steps ?? [],
        end: run?.end ?? null,
        manifest: [...(manifest ?? [])],
      },
      selected,
    );
  const open = graph.nodes.find((node) => node.attempts.some((step) => step.id === owner?.id));
  return (
    <Canvas
      graph={graph}
      size={annotations ? ANNOTATED_SIZE : SIZE}
      options={{ run, selected: open?.id, onSelect, annotations, link, counts }}
    />
  );
}
