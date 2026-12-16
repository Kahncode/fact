import type { KeyboardEvent } from "react";

import type { PanelWidth } from "@/lib/use-panel-width";

const STEP_PX = 32; // an arrow key on the handle

/** The drag handle on a side panel's inner edge (`usePanelWidth`): dragged, or moved with the arrow keys. */
export function PanelHandle({ name, sized }: { name: string; sized: PanelWidth }) {
  const { side, width, min, max, windowWidth, resize } = sized;
  const left = side === "left";
  const widthAt = (clientX: number) => (left ? clientX : windowWidth - clientX);
  const onKeyDown = (event: KeyboardEvent) => {
    const by = { ArrowLeft: STEP_PX, ArrowRight: -STEP_PX }[event.key];
    if (by === undefined) return;
    event.preventDefault();
    resize(left ? width - by : width + by, true);
  };
  return (
    <div
      role="separator"
      aria-label={`Resize the ${name}`}
      aria-orientation="vertical"
      aria-valuenow={width}
      aria-valuemin={min}
      aria-valuemax={max}
      tabIndex={0}
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          resize(widthAt(event.clientX), false);
        }
      }}
      onPointerUp={(event) => {
        event.currentTarget.releasePointerCapture(event.pointerId);
        resize(widthAt(event.clientX), true);
      }}
      className="group relative w-1.5 shrink-0 cursor-col-resize touch-none focus-visible:outline-none"
    >
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-line transition-colors group-hover:w-0.5 group-hover:bg-sage group-focus-visible:w-0.5 group-focus-visible:bg-sage"
      />
    </div>
  );
}
