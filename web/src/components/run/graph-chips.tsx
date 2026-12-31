import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";

import { Icon } from "@/components/icons";
import { NodeButton, type StageData } from "@/components/run/graph-parts";
import { nodeLook } from "@/components/run/node-look";
import { hoverProps } from "@/lib/hover-props";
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

export function ChipNodeView({ data }: NodeProps<ChipNode>) {
  const { node, backTo, count } = data;
  const taken = count !== undefined || node.attempts.length > 0;
  const look = cn(nodeLook(data, taken), "px-2 text-xs text-muted-foreground");
  return (
    <>
      <Handle type="target" position={Position.Left} id="in" className="opacity-0" />
      <Handle type="source" position={Position.Right} id="out" className="opacity-0" />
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
