// The empty states' sketches by name, and where each one's image is (`web/public/brand/sketches/`); `Sketch` in
// `components/sketches.tsx` shows them.

/** Each sketch's name, with what it means. */
export const SKETCH_NAMES = [
  "coffee", // nothing needs you: a cup of coffee, steaming
  "seedling", // no project yet: a seedling in its pot
  "ticked", // no open task: a list, every line ticked
  "clock", // no scheduled task: an alarm clock, asleep
  "folder", // no file: an empty folder with a curl of dust
  "signpost", // nothing here: a signpost pointing both ways, a question above it
  "boat", // no run yet: a paper boat on calm water, gulls overhead
] as const;

export type SketchName = (typeof SKETCH_NAMES)[number];

/** The widths `scripts/web_sketches.py` writes each sketch at, in a 3:2 box: twice the small and the large sketch. */
export const SKETCH_WIDTHS = [240, 480] as const;

/** The URL of a sketch's image at one of its widths, under `web/public/`. */
export function sketchSrc(name: SketchName, width: (typeof SKETCH_WIDTHS)[number]): string {
  return `/brand/sketches/${name}-${String(width)}.webp`;
}
