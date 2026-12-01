import { Panel, useReactFlow } from "@xyflow/react";
import { LocateFixed, Minus, Plus } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui/tooltip";

// The run graph's controls over its canvas: zoom in and out, recenter, and follow the run.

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
          "inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-md border bg-card px-1.5 text-xs text-ink-muted shadow-sm hover:bg-accent hover:text-ink",
          pressed && "border-sage text-sage-ink",
        )}
      >
        {children}
      </button>
    </Tooltip>
  );
}

/** The zoom, recenter and follow buttons over the canvas. */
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
    <Panel position="top-right" className="!m-[10px] flex gap-1">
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
        label="Recenter"
        tip="Center the view on the stage the run is at, and follow it again"
        onClick={() => {
          onCenter();
          onFollow(true);
        }}
      >
        <LocateFixed className="size-3.5" aria-hidden="true" />
      </ControlButton>
      {followable && (
        <ControlButton
          label="Follow"
          tip={
            follow
              ? "Following the run: the view pans to keep its stage centered"
              : "Follow the run: the view pans to keep its stage centered"
          }
          pressed={follow}
          onClick={() => {
            if (!follow) onCenter();
            onFollow(!follow);
          }}
        >
          Follow
        </ControlButton>
      )}
    </Panel>
  );
}
