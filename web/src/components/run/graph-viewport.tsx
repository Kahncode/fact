import { useReactFlow, useViewportStore } from "@xyflow/react";
import { useEffect, useRef } from "react";

import { ViewControls } from "@/components/run/graph-controls";
import type { Point } from "@/lib/graph-paths";

// Where the run graph's view looks (`run-graph`): following the run's cursor, or the stage picked.

/**
 * Centre on the cursor (panning only) whenever it moves while following, and on the selected stage when one is picked
 * (from the graph or the steps table): picking stops following, and until Follow or Recenter the view stays on the pick while
 * the pane resizes (the step panel opening). The controls.
 */
export function Viewport({
  cursor,
  focus,
  follow,
  still,
  onFollow,
  followable,
}: {
  cursor: Point | undefined;
  /** The selected stage's centre, if any. */
  focus: Point | undefined;
  follow: boolean;
  still: boolean;
  onFollow: (follow: boolean) => void;
  /** A run moves: it can be followed; the workflow alone cannot. */
  followable: boolean;
}) {
  const flow = useReactFlow();
  const width = useViewportStore((state) => state.width);
  const placed = useRef(false);
  const centreOn = (at: Point | undefined, animate: boolean) => {
    if (!at || width === 0) return;
    void flow.setCenter(at.x, at.y, { zoom: flow.getZoom(), duration: animate ? 300 : 0 });
  };
  useEffect(() => {
    if (!focus) return;
    onFollow(false);
    centreOn(focus, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- pan when the pick changes
  }, [focus?.x, focus?.y]);
  useEffect(() => {
    if (focus && !follow) {
      centreOn(focus, false); // the pane resized: stay on the pick
      return;
    }
    if (!follow || still || !cursor) return;
    centreOn(cursor, placed.current);
    placed.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- centre only when the cursor, the pane or Follow change
  }, [cursor?.x, cursor?.y, follow, still, width]);
  return (
    <ViewControls
      follow={follow}
      followable={followable}
      onCenter={() => {
        centreOn(cursor, true);
      }}
      onFollow={onFollow}
    />
  );
}
