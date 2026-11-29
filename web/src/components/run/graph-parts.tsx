import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Handle,
  Position,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";

import { Icon } from "@/components/icons";
import { formatDuration } from "@/lib/format";
import { smoothPath } from "@/lib/graph-layout";
import { stepKindIcon } from "@/lib/icons";
import { NODE_DOTS, NODE_STATUS_LABELS, NODE_STYLES, type GraphNode } from "@/lib/run-graph";
import { cn } from "@/lib/utils";

// The run graph's nodes and edges. Lines stay clean (Look and feel: no hand-drawn strokes on the graph): a forward
// edge follows the layout's route as a smooth curve; a back edge (a loop) arcs above the stages it spans.

/** Every graph canvas's background: soft dots on raised paper (`--graph-dot`, `--graph-bg`). */
export function GraphBackground() {
  return (
    <Background
      variant={BackgroundVariant.Dots}
      gap={12}
      size={1.25}
      color="var(--graph-dot)"
      bgColor="var(--graph-bg)"
    />
  );
}

export interface StageData extends Record<string, unknown> {
  node: GraphNode;
  lines: readonly string[];
  clickable: boolean;
  selected: boolean;
  cursor: boolean;
  /** Linked to another view of the stage (Insights' stage table): pointed at there, or picked. */
  linked?: "highlighted" | "selected" | undefined;
  /** The pointer or focus entered (true) or left (false) the node. */
  onHover?: ((hovered: boolean) => void) | undefined;
}

export type StageNode = Node<StageData, "stage">;

function describe(node: GraphNode, lines: readonly string[]): string {
  const parts = [node.label];
  if (node.status) parts.push(NODE_STATUS_LABELS[node.status]);
  if (node.attempts.length > 1) parts.push(`${String(node.attempts.length)} attempts`);
  if (node.seconds !== null) parts.push(formatDuration(node.seconds));
  parts.push(...lines);
  return parts.join(", ");
}

function StageBody({ node, lines }: { node: GraphNode; lines: readonly string[] }) {
  return (
    <>
      <span className="flex items-center gap-1.5">
        {node.status && (
          <span
            aria-hidden="true"
            className={cn("size-2.5 shrink-0 rounded-full", NODE_DOTS[node.status])}
          />
        )}
        <Icon name={stepKindIcon(node.kind)} className="size-3.5 text-ink-muted" />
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
      {lines.map((line) => (
        <span key={line} className="truncate font-mono text-xs text-muted-foreground">
          {line}
        </span>
      ))}
    </>
  );
}

export function StageNodeView({ data }: NodeProps<StageNode>) {
  const { node, lines, clickable, selected, cursor, linked, onHover } = data;
  const box = cn(
    "flex h-full w-full flex-col justify-center gap-1 rounded-md border-2 bg-card px-2.5 text-left shadow-sm",
    node.status ? NODE_STYLES[node.status] : "border-border",
    cursor && node.status && "shadow-md",
    selected && "ring-2 ring-ink",
    linked === "highlighted" && "ring-2 ring-sage/60",
    linked === "selected" && "bg-sage-soft ring-2 ring-sage",
  );
  const hover = onHover && {
    onPointerEnter: () => {
      onHover(true);
    },
    onPointerLeave: () => {
      onHover(false);
    },
    onFocus: () => {
      onHover(true);
    },
    onBlur: () => {
      onHover(false);
    },
  };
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
          aria-label={describe(node, lines)}
          aria-pressed={selected || linked === "selected"}
          data-status={node.status}
          {...hover}
          className={cn(box, "nodrag cursor-pointer", linked !== "selected" && "hover:bg-accent")}
        >
          <StageBody node={node} lines={lines} />
        </button>
      ) : (
        <div
          role="img"
          aria-label={describe(node, lines)}
          data-status={node.status}
          className={box}
        >
          <StageBody node={node} lines={lines} />
        </div>
      )}
    </>
  );
}

/** A forward edge along the layout's route, its ends on the handles. */
export function RoutedEdge({
  sourceX,
  sourceY,
  targetX,
  targetY,
  data,
  markerEnd,
  style,
}: EdgeProps) {
  const route = (data as { points?: { x: number; y: number }[] } | undefined)?.points ?? [];
  const points = [{ x: sourceX, y: sourceY }, ...route.slice(1, -1), { x: targetX, y: targetY }];
  return (
    <BaseEdge
      path={smoothPath(points)}
      {...(markerEnd && { markerEnd })}
      {...(style && { style })}
    />
  );
}

/** A back edge: from the top of its source up to the arc's top and down onto the top of its target. */
export function LoopEdge({
  sourceX,
  sourceY,
  targetX,
  targetY,
  data,
  markerEnd,
  style,
}: EdgeProps) {
  const top = (data as { top?: number } | undefined)?.top ?? Math.min(sourceY, targetY) - 32;
  const path = `M ${String(sourceX)} ${String(sourceY)} C ${String(sourceX)} ${String(top)}, ${String(targetX)} ${String(top)}, ${String(targetX)} ${String(targetY)}`;
  return <BaseEdge path={path} {...(markerEnd && { markerEnd })} {...(style && { style })} />;
}
