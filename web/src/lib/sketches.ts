// The empty states' sketches by name; `Sketch` in `components/sketches.tsx` shows them, each from its masks
// (`web/public/brand/pencil/<name>-line.webp` and `-accent.webp`, `lib/pencil.ts`).

/** Each sketch's name, with what it means. */
export const SKETCH_NAMES = [
  "coffee", // nothing needs you: a cup of coffee, steaming
  "seedling", // no project yet: a seedling in its pot
  "ticked", // no open task: a list, every line ticked
  "clock", // no scheduled task: an alarm clock, asleep
  "folder", // no file, or files deleted: an empty folder with a curl of dust
  "signpost", // nothing here: a signpost pointing both ways, a question above it
  "boat", // no run yet: a paper boat on calm water, gulls overhead
  "factory", // no runner connected: a small factory, nothing running in it
  "cups", // no chat open or said yet: two cups of coffee on a table, waiting for two
] as const;

export type SketchName = (typeof SKETCH_NAMES)[number];

/**
 * Each sketch's width over its height, as its masks are framed (`scripts/pencil_masks.py`): `Sketch` sizes each to the
 * same area, so a tall one and a wide one weigh the same. Update it when a source is recropped.
 */
export const SKETCH_ASPECTS: Record<SketchName, number> = {
  coffee: 1.2,
  seedling: 1.25,
  ticked: 0.93,
  clock: 1.1,
  folder: 1.35,
  signpost: 0.55,
  boat: 1.54,
  factory: 0.83,
  cups: 0.67,
};
