import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

// The empty states' sketches (docs/spec/11-ui-and-notifications.md, Look and feel): one pencil drawing per meaning, in
// the hand-drawn style of `hand-drawn.tsx` (a 1.6 stroke in muted ink, one accent stroke in sage). A list a filter
// emptied gets none (`NoMatch` in `states.tsx`), so a miss never reads as a real empty state.

/** The sage accent stroke of a sketch. */
function Accent({ d, width }: { d: string; width?: number }) {
  return <path d={d} className="text-sage" strokeWidth={width} />;
}

/** The muted ground line most sketches stand on. */
const GROUND = "M20 76 C 50 75, 80 77, 100 76";

const SKETCHES = {
  /** Nothing needs you: a cup of coffee, steaming. */
  coffee: (
    <>
      <path d="M38 38 C 52 39, 68 39, 82 38 L 78 66 C 77 70, 74 72, 70 72 L 50 72 C 46 72, 43 70, 42 66 Z" />
      <path d="M81 44 C 93 42, 94 57, 79 58" />
      <path d="M26 74 C 42 78, 78 78, 94 74" />
      <Accent d="M52 32 C 47 26, 57 22, 52 14" />
      <Accent d="M60 30 C 55 24, 65 20, 60 8" />
      <Accent d="M68 32 C 63 26, 73 22, 68 15" />
    </>
  ),
  /** No project yet: a seedling in its pot. */
  seedling: (
    <>
      <path d="M44 52 C 54 53, 66 53, 76 52 L 72 74 C 64 75, 56 75, 48 74 Z" />
      <path d="M41 46 C 54 45, 66 45, 79 46 L 79 52 C 66 53, 54 53, 41 52 Z" />
      <Accent d="M60 46 C 60 36, 61 30, 60 20" />
      <Accent d="M60 33 C 50 31, 44 23, 46 17 C 54 17, 60 25, 60 33" />
      <Accent d="M60 27 C 68 23, 76 17, 76 11 C 68 11, 62 17, 60 27" />
      <path d={GROUND} />
    </>
  ),
  /** No open task: a list, every line ticked. */
  ticked: (
    <>
      <path d="M36 8 C 52 9, 68 9, 84 10 L 82 74 C 66 73, 50 73, 34 72 Z" />
      {[22, 38, 54].map((y) => (
        <g key={y}>
          <path
            d={`M42 ${String(y)} L 48 ${String(y)} L 48 ${String(y + 6)} L 42 ${String(y + 6)} Z`}
          />
          <Accent d={`M43 ${String(y + 3)} L 45 ${String(y + 5)} L 50 ${String(y - 2)}`} />
          <path
            d={`M54 ${String(y + 3)} C 62 ${String(y + 2)}, 68 ${String(y + 4)}, 75 ${String(y + 3)}`}
          />
        </g>
      ))}
    </>
  ),
  /** No scheduled task: an alarm clock, asleep. */
  clock: (
    <>
      <path d="M60 44 m -20 0 a 20 20 0 1 0 40 0 a 20 20 0 1 0 -40 0" />
      <path d="M60 44 L 60 32" />
      <path d="M60 44 L 68 48" />
      <path d="M42 28 C 37 23, 41 15, 49 20" />
      <path d="M78 28 C 83 23, 79 15, 71 20" />
      <path d="M47 61 L 43 70" />
      <path d="M73 61 L 77 70" />
      <Accent d="M88 14 L 93 14 L 88 20 L 93 20" width={1.3} />
    </>
  ),
  /** No file: an empty folder with a curl of dust. */
  folder: (
    <>
      <path d="M28 24 L 50 24 L 56 30 C 68 30, 80 30, 92 31 L 92 70 C 70 71, 50 71, 28 70 Z" />
      <path d="M28 37 C 50 36, 70 37, 92 37" />
      <Accent d="M74 52 C 78 48, 84 50, 84 54 C 84 58, 78 60, 74 56" />
      <Accent d="M84 54 L 90 56 M74 56 L 68 58" width={1.3} />
    </>
  ),
  /** Nothing here: a signpost pointing both ways, a question above it. */
  signpost: (
    <>
      <path d="M60 76 L 60 18" />
      <path d="M60 24 L 86 24 L 93 30 L 86 36 L 60 36" />
      <path d="M60 42 L 34 42 L 27 48 L 34 54 L 60 54" />
      <Accent d="M54 10 C 54 4, 66 4, 66 9 C 66 13, 60 13, 60 16" width={1.3} />
      <path d="M30 76 C 50 75, 70 77, 90 76" />
    </>
  ),
  /** No run yet: a paper boat on calm water, gulls overhead. */
  boat: (
    <>
      <path d="M32 52 C 50 53, 70 53, 88 52 L 79 62 C 66 63, 54 63, 41 62 Z" />
      <path d="M46 52 L 60 24 L 74 52" />
      <path d="M60 24 L 60 52" />
      <Accent d="M12 66 C 20 62, 28 70, 36 66 C 44 62, 52 70, 60 66 C 68 62, 76 70, 84 66 C 92 62, 100 70, 108 66" />
      <Accent d="M30 74 C 38 71, 46 77, 54 74 C 62 71, 70 77, 78 74" width={1.3} />
      <path d="M88 18 C 90 15, 93 15, 95 18 C 97 15, 100 15, 102 18" />
      <path d="M76 10 C 77.5 8, 79.5 8, 81 10 C 82.5 8, 84.5 8, 86 10" strokeWidth={1.3} />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type SketchName = keyof typeof SKETCHES;

/** An empty state's pencil drawing. */
export function Sketch({ name, className }: { name: SketchName; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      data-sketch={name}
      viewBox="0 0 120 80"
      className={cn("h-20 w-30 text-ink-muted", className)}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {SKETCHES[name]}
    </svg>
  );
}
