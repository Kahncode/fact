import { cn } from "@/lib/utils";

// Hand-drawn touches (docs/spec/11-ui-and-notifications.md, Look and feel): the circled active tab, the inbox badge,
// the empty states. Pencil-like strokes that do not close cleanly; never used on data or the workflow graph.

/**
 * Loose pencil loops, each two passes as a hand circles a word: a full loop that overshoots its start, then a shorter
 * stroke retracing part of it a little off. Their bounds stay within the viewBox (x 3 to 97, y 2 to 38), so each sits
 * centred on its label.
 */
const LOOPS: readonly (readonly [string, string])[] = [
  [
    "M44 3.2 C 72 2, 96.5 8, 97 19.5 C 97.5 31, 75 37.8, 50 37.5 C 25 37.2, 2.5 31.5, 3 20 C 3.4 9.5, 26 2.4, 57 4.6",
    "M30 5.5 C 50 3, 80 4.2, 93 12",
  ],
  [
    "M60 2.6 C 84 3.4, 97.4 11, 96 21.5 C 94.6 32, 72 38.4, 46 37 C 21 35.8, 3.2 29, 4 18.5 C 4.8 8.4, 30 1.8, 51 3.8 C 58 4.4, 64 5.6, 69 7.4",
    "M8 26 C 14 33, 30 36.6, 48 36.2",
  ],
  [
    "M36 4.4 C 62 1.4, 95 5.6, 96.8 17.6 C 98.4 29.4, 78 36.8, 52 37.6 C 26 38.2, 3.6 33, 3.2 21.4 C 2.8 11, 18 4.8, 40 3.2 C 48 2.8, 55 3, 61 3.8",
    "M70 36.2 C 84 34.4, 93 29, 95.6 22",
  ],
  [
    "M52 3 C 78 2.2, 96 9.4, 96.6 20.8 C 97.2 31.6, 76 37.4, 49 37.8 C 24 38.2, 3 32.4, 3.4 19.8 C 3.8 9, 24 3.6, 45 3.4 C 54 3.4, 63 4.6, 70 6.8",
    "M4.6 16 C 6 10, 14 6.4, 26 4.6",
  ],
];

/** A word's loop, always the same for the same word and different from its neighbours'. */
function loopFor(seed: string): readonly [string, string] {
  let hash = 0;
  for (const char of seed) hash = (hash * 31 + char.charCodeAt(0)) | 0;
  return LOOPS[Math.abs(hash) % LOOPS.length] ?? ["", ""];
}

/** A loose pencil loop around its positioned parent, as if circled by hand; `seed` (its label) picks the loop. */
export function HandCircle({ seed = "", className }: { seed?: string; className?: string }) {
  const [loop, retrace] = loopFor(seed);
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 100 40"
      preserveAspectRatio="none"
      className={cn(
        // An explicit size: an absolute <svg> is a replaced element, so insets alone set its width but take its height
        // from the viewBox's ratio, and a wide label's loop would grow past its box (and the tabs' scroll container).
        "pointer-events-none absolute -top-1 -left-1.5 h-[calc(100%+0.5rem)] w-[calc(100%+0.75rem)] overflow-visible",
        className,
      )}
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
    >
      <path d={loop} strokeWidth="1.7" vectorEffect="non-scaling-stroke" />
      <path d={retrace} strokeWidth="1.1" opacity="0.7" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** A wobbly filled disc with a sketched outline, the badge's background. */
export function HandBlob({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 40 40"
      preserveAspectRatio="none"
      className={cn("pointer-events-none absolute inset-0 overflow-visible", className)}
    >
      <path
        d="M20 2 C 31 1, 39 9, 38 20 C 38 31, 30 39, 19 38 C 8 38, 1 30, 2 19 C 3 9, 10 3, 20 2 Z"
        fill="var(--status-waiting)"
      />
      <path
        d="M14 4 C 26 0, 39 7, 38 21 C 37 33, 27 40, 16 37 C 5 34, 0 24, 4 13 C 6 8, 10 5, 17 3"
        fill="none"
        stroke="var(--ink)"
        strokeWidth="1.4"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

/** The empty states' sketch: an open tray with a scribble above it. */
export function HandEmptyTray({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 120 70"
      className={cn("h-16 w-28 text-ink-muted", className)}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M12 40 L 30 41 C 34 50, 40 53, 60 52 C 80 52, 86 49, 90 40 L 109 39" />
      <path d="M11 41 C 10 52, 11 60, 13 64 C 45 66, 80 66, 108 63 C 110 56, 110 47, 109 38" />
      <path d="M12 40 L 28 15 C 50 13, 72 14, 92 14 L 108 39" />
      <path d="M46 6 C 52 2, 56 9, 61 5 C 66 1, 70 8, 75 4" className="text-sage" />
    </svg>
  );
}
