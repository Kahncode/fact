import { SKETCH_WIDTHS, type SketchName, sketchSrc } from "@/lib/sketches";
import { cn } from "@/lib/utils";

export type { SketchName };

// The empty states' sketches (docs/spec/11-ui-and-notifications.md, Look and feel): one pencil drawing per meaning, a
// scene generated in the logomark's style (graphite on cream, one sage accent). The originals and their prompts are in
// `web/public/brand/sketches/` (README.md there); `scripts/web_sketches.py` makes each a transparent `.webp` at two
// sizes, so it sits on the page's paper with no square around it. A list a filter emptied gets none (`NoMatch` in
// `states.tsx`), so a miss never reads as a real empty state.

/** An empty state's pencil drawing, fitted into its 3:2 box (120 x 80 px unless `className` sizes it). */
export function Sketch({ name, className }: { name: SketchName; className?: string }) {
  const [small, large] = SKETCH_WIDTHS;
  return (
    <img
      alt=""
      aria-hidden="true"
      data-sketch={name}
      src={sketchSrc(name, large)}
      srcSet={`${sketchSrc(name, small)} ${String(small)}w, ${sketchSrc(name, large)} ${String(large)}w`}
      // Each file's width descriptor is its 3:2 box's (the drawing is fitted inside it). The largest box is 240 px wide:
      // a 1x screen takes the small file, a 2x screen the large one.
      sizes="240px"
      decoding="async"
      className={cn("h-20 w-30 object-contain select-none", className)}
      draggable={false}
    />
  );
}
