import { PencilImage } from "@/components/pencil-image";
import type { SketchName } from "@/lib/sketches";
import { cn } from "@/lib/utils";

export type { SketchName };

// The empty states' sketches (docs/spec/11-ui-and-notifications.md, Look and feel): one pencil drawing per meaning, a
// scene generated in the logomark's style. The sources and their prompts are in `brand/pencil/sketches/` (README.md
// there); each is drawn from its two masks in the page's `ink` and `sage` (`PencilImage`), so it sits on the paper
// with no square around it in both themes. A list a filter emptied gets none (`NoMatch` in `states.tsx`), so a miss
// never reads as a real empty state.

/** An empty state's pencil drawing, a square centred in its 3:2 box (120 x 80 px unless `className` sizes it). */
export function Sketch({ name, className }: { name: SketchName; className?: string }) {
  return (
    <div
      aria-hidden="true"
      data-sketch={name}
      className={cn("flex h-20 w-30 shrink-0 justify-center", className)}
    >
      <PencilImage name={name} className="h-full" />
    </div>
  );
}
