import type { CSSProperties } from "react";

import { PencilImage } from "@/components/pencil-image";
import { SKETCH_ASPECTS, type SketchName } from "@/lib/sketches";
import { cn } from "@/lib/utils";

export type { SketchName };

// The empty states' sketches (docs/design/patterns.md, Look and feel): one pencil drawing per meaning, a
// scene generated in the logomark's style. The sources and their prompts are in `brand/pencil/` (README.md there);
// each is drawn from its two masks in the page's `ink` and `sage` (`PencilImage`), so it sits on the paper
// with no square around it in both themes. A list a filter emptied gets none (`NoMatch` in `states.tsx`), so a miss
// never reads as a real empty state.

/**
 * How big a sketch is: `page` when the empty state is a page's or tab's whole content, `section` for a panel or a main
 * section within a page, `small` for a list among several on a page that shows other things.
 */
export type SketchSize = "page" | "section" | "small";

// The side of the square each sketch's area equals; its box takes the sketch's own aspect, so the drawing fills it.
const SIDE: Record<SketchSize, string> = {
  page: "[--sketch-side:11rem] sm:[--sketch-side:16rem]",
  section: "[--sketch-side:8rem]",
  small: "[--sketch-side:4rem]",
};

/** An empty state's pencil drawing, every sketch the same area at a size, in a box of its own aspect. */
export function Sketch({ name, size }: { name: SketchName; size: SketchSize }) {
  const root = Math.sqrt(SKETCH_ASPECTS[name]);
  const style = {
    width: `calc(var(--sketch-side) * ${root.toFixed(3)})`,
    height: `calc(var(--sketch-side) / ${root.toFixed(3)})`,
  } satisfies CSSProperties;
  return (
    <div
      aria-hidden="true"
      data-sketch={name}
      className={cn("flex shrink-0", SIDE[size])}
      style={style}
    >
      <PencilImage name={name} className="size-full" />
    </div>
  );
}
