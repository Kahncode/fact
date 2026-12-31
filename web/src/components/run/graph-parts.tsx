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
import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { nodeLook } from "@/components/run/node-look";
import { formatDuration } from "@/lib/format";
import { hoverProps } from "@/lib/hover-props";
import { STEP_EXECUTOR_ICONS } from "@/lib/icons";
import { StatusDot } from "@/components/ui/status-dot";
import { Tooltip } from "@/components/ui/tooltip";
import { NODE_DOTS, NODE_STATUS_LABELS, type GraphNode } from "@/lib/run-graph";
import { cn } from "@/lib/utils";

// The run graph's main-path nodes, its edges, and what its chips (`graph-chips`) share with them. Lines stay clean (Look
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
  /** Pointed at, or at the other end of a link of what is. */
  near: boolean;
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
      </span>
      {node.status && (
        <span className="flex justify-between gap-2 text-xs text-muted-foreground">
          <span className="flex gap-1.5">
            {NODE_STATUS_LABELS[node.status]}
            {node.attempts.length > 1 && (
              <span
                aria-hidden="true"
                data-badge="attempts"
                className="font-mono font-bold text-foreground"
              >
                ×{node.attempts.length}
              </span>
            )}
          </span>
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

const FOCUS_RING = "outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50";

/**
 * A node's box: a button when it opens something, else an image of what it says. Hovered or focused, it says what the
 * step does; without a description it says nothing, and an image takes no focus.
 */
export function NodeButton({
  data,
  className,
  also,
  children,
}: {
  data: StageData;
  className: string;
  /** What its name says beside its status and numbers. */
  also?: string | undefined;
  children: ReactNode;
}) {
  const { node, lines, clickable, selected, linked, onHover } = data;
  const chosen = selected || linked === "selected";
  const name = describe(node, also ? [...lines, also] : lines);
  if (!clickable)
    return (
      <Tooltip content={node.description}>
        <div
          role="img"
          aria-label={name}
          data-status={node.status}
          {...(node.description && { tabIndex: 0 })}
          className={cn(className, FOCUS_RING)}
          {...(onHover && hoverProps(onHover))}
        >
          {children}
        </div>
      </Tooltip>
    );
  // React Flow's `onNodeClick` selects: a click (or Enter) on the button bubbles to the node
  return (
    <Tooltip content={node.description}>
      <button
        type="button"
        aria-label={name}
        aria-pressed={chosen}
        data-status={node.status}
        {...(onHover && hoverProps(onHover))}
        className={cn(className, "nodrag cursor-pointer", !chosen && "hover:bg-accent")}
      >
        {children}
      </button>
    </Tooltip>
  );
}

export function StageNodeView({ data }: NodeProps<StageNode>) {
  const { node, lines, cursor } = data;
  const box = cn(
    nodeLook(data, true),
    "gap-1 px-2.5 shadow-sm",
    cursor && node.status && "shadow-popover",
  );
  return (
    <>
      <Handle type="target" position={Position.Left} id="in" className="opacity-0" />
      <Handle type="source" position={Position.Right} id="out" className="opacity-0" />
      <NodeButton data={data} className={box}>
        <StageBody node={node} lines={lines} />
      </NodeButton>
    </>
  );
}

const HOVER_WIDTH = 10; // where pointing at an edge counts: edges side by side are as close as 6 px

/** An edge along the path the layout drew for it (`@/lib/graph-layout`), between its nodes' handles. */
export function PathEdge({ data, markerEnd, style }: EdgeProps) {
  const { path = "" } = (data as { path?: string } | undefined) ?? {};
  return (
    <BaseEdge
      path={path}
      interactionWidth={HOVER_WIDTH}
      {...(markerEnd && { markerEnd })}
      {...(style && { style })}
    />
  );
}
