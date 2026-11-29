import { cn } from "@/lib/utils";

// Hand-drawn touches (docs/spec/11-ui-and-notifications.md, Look and feel): the circled active tab, the inbox badge,
// the empty states. Pencil-like strokes that do not close cleanly; never used on data or the workflow graph.

/** A loose pencil loop around its positioned parent, as if circled by hand. */
export function HandCircle({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 100 40"
      preserveAspectRatio="none"
      className={cn(
        "pointer-events-none absolute -inset-x-2 -inset-y-1.5 overflow-visible",
        className,
      )}
    >
      <path
        d="M10 14 C 22 3, 70 1, 90 9 C 101 14, 98 29, 80 35 C 58 41, 22 40, 8 31 C -1 25, 3 13, 18 8 C 26 5, 36 4, 44 4"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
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
