// The app's generated pencil images and where their masks are (`web/public/brand/pencil/`, written from the sources
// in `brand/pencil/` by `scripts/pencil_masks.py`); `PencilImage` in `components/pencil-image.tsx` draws them.
import type { SketchName } from "@/lib/sketches";

/** An image the app shows: the logomark, or an empty state's sketch. */
export type PencilName = "logomark" | SketchName;

/** Its two masks: the accent under, the pencil over. */
export type PencilLayer = "accent" | "line";

/** The URL of one of an image's masks, under `web/public/`. */
export function pencilMask(name: PencilName, layer: PencilLayer): string {
  return `/brand/pencil/${name}-${layer}.webp`;
}
