import { useRef, type KeyboardEvent, type PointerEvent } from "react";

const STEP_PX = 32; // an arrow key on the handle

/**
 * The drag handle of a field docked at the window's bottom, which grows upwards: its whole top edge, with the grip in
 * its top right corner. Dragged, moved with the arrow keys, or double-clicked to size itself to its text again. It sits in
 * the `relative` wrapper of the `textarea` it resizes, at its top.
 */
export function HeightHandle({
  name,
  min,
  max,
  onResize,
}: {
  name: string;
  min: number;
  max: number;
  /** The height wanted, within the bounds; undefined: its text's own. */
  onResize: (height: number | undefined) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const from = useRef({ y: 0, height: 0 });
  const current = () => ref.current?.parentElement?.querySelector("textarea")?.offsetHeight ?? min;
  const resize = (height: number) => {
    onResize(Math.round(Math.min(Math.max(height, min), max)));
  };
  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    // a click alone, as each of a double click's, moves nothing
    if (event.clientY === from.current.y) return;
    resize(from.current.height + from.current.y - event.clientY);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const by = { ArrowUp: STEP_PX, ArrowDown: -STEP_PX }[event.key];
    if (by === undefined) return;
    event.preventDefault();
    resize(current() + by);
  };
  return (
    <div
      ref={ref}
      role="separator"
      aria-label={`Resize the ${name}`}
      aria-orientation="horizontal"
      tabIndex={0}
      title="Drag to resize, double-click to fit the text"
      onKeyDown={onKeyDown}
      onDoubleClick={() => {
        onResize(undefined);
      }}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        from.current = { y: event.clientY, height: current() };
      }}
      onPointerMove={onMove}
      className="group absolute inset-x-0 -top-1 z-10 h-2 cursor-ns-resize touch-none focus-visible:outline-none"
    >
      <span
        aria-hidden="true"
        className="absolute top-1 right-0 grid size-5 place-items-center rounded-tr-md text-ink-muted transition-colors group-hover:text-sage-ink group-focus-visible:text-sage-ink group-focus-visible:ring-[3px] group-focus-visible:ring-ring/50"
      >
        <svg viewBox="0 0 10 10" className="size-2.5" stroke="currentColor" strokeLinecap="round">
          <path d="M1 1 9 9M5 1 9 5" />
        </svg>
      </span>
    </div>
  );
}
