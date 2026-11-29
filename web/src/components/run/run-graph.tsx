import "@xyflow/react/dist/base.css";

import {
  BaseEdge,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeHandle,
  type NodeProps,
} from "@xyflow/react";

import type { Schemas } from "@/api/client";
import { formatDuration } from "@/lib/format";
import {
  buildGraph,
  NODE_DOTS,
  NODE_STATUS_LABELS,
  NODE_STYLES,
  type GraphNode,
} from "@/lib/run-graph";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];
type Stage = Schemas["ManifestStage"];

// The run graph (docs/spec/11-ui-and-notifications.md, Run graph): the workflow's stages left to right, each node with
// its status, total duration and an `×n` badge once it ran more than once; a `loops_to` is a curved back-arrow above
// the nodes. Lines stay clean (Look and feel: no hand-drawn strokes on the graph). Without a run (Insights) the nodes
// carry no status and are not clickable.

const WIDTH = 168;
const HEIGHT = 64;
const GAP = 56;

interface StageData extends Record<string, unknown> {
  node: GraphNode;
  clickable: boolean;
  selected: boolean;
}

type StageNode = Node<StageData, "stage">;

function describe(node: GraphNode): string {
  const parts = [node.label];
  if (node.status) parts.push(NODE_STATUS_LABELS[node.status]);
  if (node.attempts.length > 1) parts.push(`${String(node.attempts.length)} attempts`);
  if (node.seconds !== null) parts.push(formatDuration(node.seconds));
  return parts.join(", ");
}

function StageBody({ node }: { node: GraphNode }) {
  return (
    <>
      <span className="flex items-center gap-1.5">
        {node.status && (
          <span
            aria-hidden="true"
            className={cn("size-2.5 shrink-0 rounded-full", NODE_DOTS[node.status])}
          />
        )}
        <span className="truncate text-sm font-medium">{node.label}</span>
        {node.attempts.length > 1 && (
          <span
            aria-hidden="true"
            data-badge="attempts"
            className="ml-auto rounded-sm bg-paper-sunken px-1 font-mono text-xs font-bold"
          >
            ×{node.attempts.length}
          </span>
        )}
      </span>
      {node.status && (
        <span className="flex justify-between gap-2 text-xs text-muted-foreground">
          <span>{NODE_STATUS_LABELS[node.status]}</span>
          {node.seconds !== null && (
            <span className="font-mono">{formatDuration(node.seconds)}</span>
          )}
        </span>
      )}
    </>
  );
}

function StageNodeView({ data }: NodeProps<StageNode>) {
  const { node, clickable, selected } = data;
  const box = cn(
    "flex h-full w-full flex-col justify-center gap-1 rounded-md border-2 bg-card px-2.5 text-left",
    node.status ? NODE_STYLES[node.status] : "border-border",
    selected && "ring-2 ring-ink",
  );
  return (
    <>
      <Handle type="target" position={Position.Left} id="in" className="opacity-0" />
      <Handle type="source" position={Position.Right} id="out" className="opacity-0" />
      <Handle type="target" position={Position.Top} id="loop-in" className="opacity-0" />
      <Handle type="source" position={Position.Top} id="loop-out" className="opacity-0" />
      {/* React Flow's `onNodeClick` selects: a click (or Enter) on the button bubbles to the node. */}
      {clickable ? (
        <button
          type="button"
          aria-label={describe(node)}
          aria-pressed={selected}
          data-status={node.status}
          className={cn(box, "nodrag nopan cursor-pointer hover:bg-accent")}
        >
          <StageBody node={node} />
        </button>
      ) : (
        <div role="img" aria-label={describe(node)} data-status={node.status} className={box}>
          <StageBody node={node} />
        </div>
      )}
    </>
  );
}

/** A back-arrow: from the top of the stage that loops to the top of the one it loops to, curving above the row. */
function LoopEdge({ sourceX, sourceY, targetX, targetY, markerEnd, style }: EdgeProps) {
  const lift = Math.min(28 + Math.abs(sourceX - targetX) * 0.12, 56); // stays inside the pane
  const top = Math.min(sourceY, targetY) - lift;
  const path = `M ${String(sourceX)} ${String(sourceY)} C ${String(sourceX)} ${String(top)}, ${String(targetX)} ${String(top)}, ${String(targetX)} ${String(targetY)}`;
  return <BaseEdge path={path} {...(markerEnd && { markerEnd })} {...(style && { style })} />;
}

const NODE_TYPES = { stage: StageNodeView };
const EDGE_TYPES = { loop: LoopEdge };

const HANDLES: NodeHandle[] = [
  { id: "in", type: "target", position: Position.Left, x: 0, y: HEIGHT / 2 },
  { id: "out", type: "source", position: Position.Right, x: WIDTH, y: HEIGHT / 2 },
  { id: "loop-in", type: "target", position: Position.Top, x: WIDTH * 0.35, y: 0 },
  { id: "loop-out", type: "source", position: Position.Top, x: WIDTH * 0.65, y: 0 },
];

const LINE = { stroke: "var(--ink-muted)", strokeWidth: 1.5 };

export function RunGraph({
  manifest,
  run,
  now,
  selected,
  onSelect,
}: {
  manifest: readonly Stage[] | null | undefined;
  /** The run whose steps give each node its status; leave it out to draw the workflow alone (Insights). */
  run?: Pick<Run, "steps" | "status"> | undefined;
  now: Date;
  /** The selected step's stage is outlined. */
  selected?: Step | undefined;
  onSelect?: (step: Step) => void;
}) {
  const graph = buildGraph(
    manifest,
    run && { steps: run.steps, finished: run.status === "finished" },
    now,
  );
  if (graph.nodes.length === 0) {
    return <p className="text-sm text-muted-foreground">No stages recorded.</p>;
  }
  const nodes: StageNode[] = graph.nodes.map((node, index) => ({
    id: node.stage,
    type: "stage",
    position: { x: index * (WIDTH + GAP), y: 0 },
    width: WIDTH,
    height: HEIGHT,
    handles: HANDLES,
    data: {
      node,
      clickable: Boolean(run && onSelect && node.attempts.length > 0),
      selected: selected?.stage_id === node.stage,
    },
  }));
  const label = (stage: string) => graph.nodes.find((node) => node.stage === stage)?.label ?? stage;
  const edges: Edge[] = graph.edges.map((edge) => ({
    id: `${edge.loop ? "loop" : "next"}:${edge.source}->${edge.target}`,
    source: edge.source,
    target: edge.target,
    sourceHandle: edge.loop ? "loop-out" : "out",
    targetHandle: edge.loop ? "loop-in" : "in",
    ...(edge.loop && { type: "loop" }),
    style: LINE,
    markerEnd: { type: MarkerType.ArrowClosed, color: "var(--ink-muted)", width: 16, height: 16 },
    focusable: false,
    ariaLabel: edge.loop
      ? `${label(edge.source)} loops back to ${label(edge.target)}`
      : `${label(edge.source)} to ${label(edge.target)}`,
  }));
  const width = graph.nodes.length * (WIDTH + GAP) - GAP;
  return (
    <section aria-label="Run graph" className="overflow-x-auto">
      <div style={{ minWidth: `${String(width + 32)}px` }} className="h-40">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          fitView
          fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
          onNodeClick={(_, clicked) => {
            const latest = clicked.data.node.attempts.at(-1);
            if (clicked.data.clickable && latest) onSelect?.(latest);
          }}
          nodesDraggable={false}
          nodesFocusable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          panOnDrag={false}
          zoomOnScroll={false}
          zoomOnPinch={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
        />
      </div>
    </section>
  );
}
