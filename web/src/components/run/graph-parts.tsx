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
import { labelPoint } from "@/lib/edge-labels";
import { formatDuration } from "@/lib/format";
import { STEP_EXECUTOR_ICONS } from "@/lib/icons";
import { StatusDot } from "@/components/ui/status-dot";
import { NODE_DOTS, NODE_STATUS_LABELS, NODE_STYLES, type GraphNode } from "@/lib/run-graph";
import { cn } from "@/lib/utils";

// The run graph's nodes and edges, the "From any agent step" box and an alternative path's note. Lines stay clean (Look
// and feel: no hand-drawn strokes on the graph): every edge follows the path the layout drew for it.

/** Every graph canvas's background: soft dots on raised paper (`--graph-dot` on `--paper-raised`). */
export function GraphBackground() {
  return (
    <Background
      variant={BackgroundVariant.Dots}
      gap={12}
      size={1.25}
      color="var(--graph-dot)"
      bgColor="var(--paper-raised)"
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
export type BoxNode = Node<Record<string, never>, "box">;
export type NoteNode = Node<{ text: string }, "note">;

/** Around the stages any agent step can lead to. */
export function BoxNodeView() {
  return (
    <div className="h-full w-full rounded-md border border-dashed border-(--graph-untaken) px-3 py-1.5 text-xs text-muted-foreground">
      From any agent step
    </div>
  );
}

/** Where an alternative path goes when it returns further back than an edge is drawn. */
export function NoteNodeView({ data }: NodeProps<NoteNode>) {
  return <p className="text-xs whitespace-nowrap text-muted-foreground">{data.text}</p>;
}

function describe(node: GraphNode, lines: readonly string[]): string {
  const parts = [node.label];
  if (node.status) parts.push(NODE_STATUS_LABELS[node.status]);
  if (node.attempts.length > 1) parts.push(`${String(node.attempts.length)} attempts`);
  if (node.seconds !== null) parts.push(formatDuration(node.seconds));
  if (node.limitNote) parts.push(node.limitNote);
  parts.push(...node.warnings, ...lines);
  return parts.join(", ");
}

function StageBody({ node, lines }: { node: GraphNode; lines: readonly string[] }) {
  return (
    <>
      <span className="flex items-center gap-1.5">
        {node.status && <StatusDot status={NODE_DOTS[node.status]} />}
        <Icon
          name={node.executor ? STEP_EXECUTOR_ICONS[node.executor] : "script"}
          className="size-3.5 text-ink-muted"
        />
        <span className="truncate text-sm font-medium">{node.label}</span>
        {node.warnings.length > 0 && (
          <span className="ml-auto inline-flex" title={node.warnings.join("\n")}>
            <Icon name="error" className="size-3.5 text-status-waiting" />
          </span>
        )}
        {node.attempts.length > 1 && (
          <span
            aria-hidden="true"
            data-badge="attempts"
            className={cn(
              "rounded-sm bg-paper-sunken px-1 font-mono text-xs font-bold",
              node.warnings.length === 0 && "ml-auto",
            )}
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
      {node.limitNote && (
        <span className="line-clamp-2 text-xs text-muted-foreground" title={node.limitNote}>
          {node.limitNote}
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
    cursor && node.status && "shadow-popover",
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

/** An edge along the path the layout drew for it (`@/lib/graph-layout`), between its nodes' handles. */
export function PathEdge({ data, markerEnd, style }: EdgeProps) {
  const { path = "", share } = (data as { path?: string; share?: string } | undefined) ?? {};
  const at = share ? labelPoint(path) : undefined;
  return (
    <BaseEdge
      path={path}
      {...(markerEnd && { markerEnd })}
      {...(style && { style })}
      {...(at && {
        label: share,
        labelX: at.x,
        labelY: at.y,
        labelShowBg: true,
        labelStyle: {
          fill: "var(--ink)",
          fontFamily: "var(--font-mono)",
          fontSize: 12,
          fontWeight: 600,
        },
        labelBgStyle: { fill: "var(--paper-raised)" },
      })}
    />
  );
}
