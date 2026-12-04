import { Panel, useReactFlow } from "@xyflow/react";
import { LocateFixed, Minus, Plus } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui/tooltip";

// The run graph's controls over its canvas: zoom in and out, and one button that follows the run (centers on its stage
// and keeps it centered; pressed while following, with the selected `sage-soft` fill) or, for a workflow alone, which
// does not move, recenters. Floating over the canvas, each is a small bordered card button with the popover shadow.

function ControlButton({
  label,
  tip,
  pressed,
  onClick,
  children,
}: {
  label: string;
  /** What the button does, in a sentence. */
  tip: string;
  pressed?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <Tooltip content={tip} side="bottom">
      <button
        type="button"
        aria-label={label}
        aria-pressed={pressed}
        onClick={onClick}
        className={cn(
          "inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-md border bg-card px-1.5 text-xs text-ink-muted shadow-popover transition-colors hover:bg-accent hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          pressed && "border-sage-ink bg-sage-soft text-sage-ink",
        )}
      >
        {children}
      </button>
    </Tooltip>
  );
}

/** The zoom buttons and the follow (or recenter) button over the canvas. */
export function ViewControls({
  follow,
  followable,
  onCenter,
  onFollow,
}: {
  follow: boolean;
  followable: boolean;
  onCenter: () => void;
  onFollow: (follow: boolean) => void;
}) {
  const flow = useReactFlow();
  return (
    <Panel position="top-right" className="!m-3 flex gap-1">
      <ControlButton
        label="Zoom in"
        tip="Zoom in"
        onClick={() => void flow.zoomIn({ duration: 150 })}
      >
        <Plus className="size-3.5" aria-hidden="true" />
      </ControlButton>
      <ControlButton
        label="Zoom out"
        tip="Zoom out"
        onClick={() => void flow.zoomOut({ duration: 150 })}
      >
        <Minus className="size-3.5" aria-hidden="true" />
      </ControlButton>
      <ControlButton
        label={followable ? "Follow the run" : "Recenter"}
        tip={
          !followable
            ? "Center the view on the workflow"
            : follow
              ? "Following the run: the view pans to keep its stage centered. Click to stop"
              : "Follow the run: center on its stage and keep it centered"
        }
        {...(followable && { pressed: follow })}
        onClick={() => {
          if (!followable) {
            onCenter();
            return;
          }
          if (!follow) onCenter();
          onFollow(!follow);
        }}
      >
        <LocateFixed className="size-3.5" aria-hidden="true" />
      </ControlButton>
    </Panel>
  );
}
