import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";

import { Icon } from "@/components/icons";
import { NodeButton, type StageData } from "@/components/run/graph-parts";
import { hoverProps } from "@/lib/hover-props";
import type { NodeStatus } from "@/lib/run-graph";
import { cn } from "@/lib/utils";

// What hangs under a stage of the run graph: the chip of a step off the main path, and what a failed stage's way back
// says ("Failed ×2"). Pointing at either, or selecting it, brings out its way back and what ran again.

export interface ChipData extends StageData {
  /** The stage it goes back to, by name. */
  backTo: string | undefined;
  /** The run took it, or on Insights runs did: "×2", or their share. */
  count: string | undefined;
}

export type ChipNode = Node<ChipData, "chip">;

/** Its look once a run took it: its status's border while that asks to be seen. */
const TAKEN: Partial<Record<NodeStatus, string>> = {
  running: "border-status-running bg-card",
  waiting: "border-status-waiting bg-card",
  failed: "border-status-failed bg-card",
};

export function ChipNodeView({ data }: NodeProps<ChipNode>) {
  const { node, backTo, count, linked, selected, again } = data;
  const taken = count !== undefined || node.attempts.length > 0;
  const look = cn(
    "flex h-full w-full flex-col justify-center rounded-md border px-2 text-left text-xs text-muted-foreground",
    taken ? ((node.status && TAKEN[node.status]) ?? "border-sage-ink bg-sage-soft") : "border-line",
    !taken && "bg-card",
    selected && "ring-2 ring-ink",
    linked === "highlighted" && "ring-2 ring-sage/60",
    linked === "selected" && "ring-2 ring-sage",
    again && "bg-sage-soft",
  );
  return (
    <>
      <Handle type="target" position={Position.Left} id="in" className="opacity-0" />
      <Handle type="source" position={Position.Left} id="out" className="opacity-0" />
      <NodeButton data={data} className={look} also={backTo && `back to ${backTo}`}>
        <span className="flex items-center gap-1.5">
          <span className={cn("truncate", taken && "font-medium text-foreground")}>
            {node.label}
          </span>
          {node.warnings.length > 0 && (
            <span className="inline-flex" title={node.warnings.join("\n")}>
              <Icon name="error" className="size-3 text-status-waiting" />
            </span>
          )}
          {count && (
            <span aria-hidden="true" className="ml-auto font-mono font-bold text-foreground">
              {count}
            </span>
          )}
        </span>
        {backTo && <span className="truncate">↺ back to {backTo}</span>}
      </NodeButton>
    </>
  );
}

export interface FailureData extends Record<string, unknown> {
  /** "×2", or on Insights the share of the runs. */
  count: string | undefined;
  /** The failed stage and the one the run went back to, by name. */
  from: string;
  to: string;
  pressed: boolean;
  onHover: (hovered: boolean) => void;
  onPress: () => void;
}

export type FailureNode = Node<FailureData, "failure">;

/** Beside a failed stage's way back; a press keeps the way back out, for a screen with no pointer. */
export function FailureNodeView({ data }: NodeProps<FailureNode>) {
  const { count, from, to, pressed, onHover, onPress } = data;
  return (
    <button
      type="button"
      aria-label={["Failed", count].filter(Boolean).join(" ") + `: ${from} back to ${to}`}
      aria-pressed={pressed}
      onClick={onPress}
      {...hoverProps(onHover)}
      className="nodrag cursor-pointer rounded-sm px-0.5 text-xs font-medium whitespace-nowrap hover:underline"
    >
      {["Failed", count].filter(Boolean).join(" ")}
    </button>
  );
}
