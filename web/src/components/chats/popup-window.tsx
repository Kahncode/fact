import {
  useRef,
  type CSSProperties,
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
  type ReactNode,
} from "react";

import {
  MIN_HEIGHT_PX,
  MIN_WIDTH_PX,
  moveBox,
  resizeBox,
  usePopupBox,
  type Box,
  type Edges,
} from "@/lib/use-popup-box";
import { cn } from "@/lib/utils";

// The popup's window (docs/design/components-product.md, ChatPopup): dragged by its header, resized from its edges and
// corners. It holds the box, so a drag draws the window again and not the chat in it.

const STEP_PX = 32; // an arrow key on an edge
const DRAG_PX = 4; // a press that moves less is a click, as on the title

/** A drag of the box by the pointer: `drag` takes the box it began with and how far the pointer went. */
function useDrag(box: Box, drag: (from: Box, dx: number, dy: number, save: boolean) => void) {
  const from = useRef<{ x: number; y: number; box: Box } | null>(null);
  const moved = useRef(false);
  const follow = (event: PointerEvent, save: boolean) => {
    if (!from.current) return;
    const dx = event.clientX - from.current.x;
    const dy = event.clientY - from.current.y;
    if (Math.hypot(dx, dy) >= DRAG_PX) moved.current = true;
    if (moved.current) drag(from.current.box, dx, dy, save);
  };
  const end = (event: PointerEvent) => {
    follow(event, true);
    from.current = null;
  };
  return {
    onPointerDown: (event: PointerEvent) => {
      const target = event.target as Element;
      if (event.button !== 0 || target.closest("[data-popover]")) return; // a menu open in the header
      // held by what was pressed, not by the header: a click on a button stays that button's
      target.setPointerCapture(event.pointerId);
      from.current = { x: event.clientX, y: event.clientY, box };
      moved.current = false;
    },
    onPointerMove: (event: PointerEvent) => {
      follow(event, false);
    },
    onPointerUp: end,
    onPointerCancel: () => {
      if (from.current && moved.current) drag(from.current.box, 0, 0, true);
      from.current = null;
    },
    /** The click that ends a drag presses nothing; one from the keyboard (`detail` 0) is no drag's. */
    onClickCapture: (event: MouseEvent) => {
      if (!moved.current || event.detail === 0) return;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}

type Placed = ReturnType<typeof usePopupBox>;

function EdgeHandle({
  edges,
  placed,
  className,
}: {
  edges: Edges;
  placed: Placed;
  className: string;
}) {
  const { box, size, place } = placed;
  const drag = useDrag(box, (from, dx, dy, save) => {
    place(resizeBox(from, edges, dx, dy, size), save);
  });
  return <div aria-hidden="true" {...drag} className={cn("absolute touch-none", className)} />;
}

/** An edge the keyboard resizes too, as a `PanelHandle`: the left one its width, the bottom one its height. */
function KeyEdge({ side, placed }: { side: "left" | "bottom"; placed: Placed }) {
  const { box, size, place } = placed;
  const left = side === "left";
  const edges: Edges = left ? { x: -1, y: 0 } : { x: 0, y: 1 };
  const drag = useDrag(box, (from, dx, dy, save) => {
    place(resizeBox(from, edges, dx, dy, size), save);
  });
  const onKeyDown = (event: KeyboardEvent) => {
    const keys: Partial<Record<string, number>> = left
      ? { ArrowLeft: -STEP_PX, ArrowRight: STEP_PX }
      : { ArrowUp: -STEP_PX, ArrowDown: STEP_PX };
    const by = keys[event.key];
    if (by === undefined) return;
    event.preventDefault();
    place(resizeBox(box, edges, by, by, size), true);
  };
  return (
    <div
      role="separator"
      aria-label={left ? "Resize the chat's width" : "Resize the chat's height"}
      aria-orientation={left ? "vertical" : "horizontal"}
      aria-valuenow={Math.round(left ? box.width : box.height)}
      aria-valuemin={left ? MIN_WIDTH_PX : MIN_HEIGHT_PX}
      aria-valuemax={Math.round(
        left
          ? resizeBox(box, edges, -size.width, 0, size).width
          : resizeBox(box, edges, 0, size.height, size).height,
      )}
      tabIndex={0}
      onKeyDown={onKeyDown}
      {...drag}
      className={cn(
        "absolute touch-none focus-visible:bg-sage focus-visible:outline-none",
        left
          ? "inset-y-2 -left-1.5 w-1.5 cursor-ew-resize"
          : "inset-x-2 -bottom-1.5 h-1.5 cursor-ns-resize",
      )}
    />
  );
}

export function PopupWindow({
  title,
  onKeyDown,
  header,
  children,
}: {
  title: string;
  onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
  /** What it is dragged by. */
  header: ReactNode;
  children: ReactNode;
}) {
  const placed = usePopupBox();
  const { box, size, place } = placed;
  const drag = useDrag(box, (from, dx, dy, save) => {
    place(moveBox(from, dx, dy, size), save);
  });
  // what its chat caps by the window's height is capped by the popup's (`--popup-height`)
  const style = { ...box, "--popup-height": `${String(box.height)}px` } as CSSProperties;
  return (
    <section
      role="dialog"
      aria-label={title}
      tabIndex={-1}
      onKeyDown={onKeyDown}
      style={style}
      className="fixed z-40 outline-none"
    >
      <div className="flex h-full flex-col overflow-hidden rounded-md border bg-card text-card-foreground shadow-popover">
        <div
          {...drag}
          className="shrink-0 cursor-grab touch-none select-none active:cursor-grabbing"
        >
          {header}
        </div>
        {children}
      </div>
      {/* outside its border, clear of the conversation's scrollbar */}
      <EdgeHandle
        edges={{ x: 0, y: -1 }}
        placed={placed}
        className="inset-x-2 -top-1.5 h-1.5 cursor-ns-resize"
      />
      <EdgeHandle
        edges={{ x: 1, y: 0 }}
        placed={placed}
        className="inset-y-2 -right-1.5 w-1.5 cursor-ew-resize"
      />
      <KeyEdge side="left" placed={placed} />
      <KeyEdge side="bottom" placed={placed} />
      <EdgeHandle
        edges={{ x: -1, y: -1 }}
        placed={placed}
        className="-top-1.5 -left-1.5 size-3.5 cursor-nwse-resize"
      />
      <EdgeHandle
        edges={{ x: 1, y: -1 }}
        placed={placed}
        className="-top-1.5 -right-1.5 size-3.5 cursor-nesw-resize"
      />
      <EdgeHandle
        edges={{ x: -1, y: 1 }}
        placed={placed}
        className="-bottom-1.5 -left-1.5 size-3.5 cursor-nesw-resize"
      />
      <EdgeHandle
        edges={{ x: 1, y: 1 }}
        placed={placed}
        className="-right-1.5 -bottom-1.5 size-3.5 cursor-nwse-resize"
      />
    </section>
  );
}
