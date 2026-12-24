import { StepButtons } from "@/components/output/step-buttons";
import { useNarrow } from "@/lib/narrow";

// `N errors ‹ ›` (docs/spec/ui-runs.md, Reading a transcript): a transcript's errors, the previous and the next, wrapping
// at the ends. In the transcript's bar; on a narrow window docked at the bottom of the step's page, under the thumb.

export function ErrorStepper({ count, onStep }: { count: number; onStep: (by: number) => void }) {
  const errors = `${String(count)} ${count === 1 ? "error" : "errors"}`;
  if (useNarrow())
    return (
      <div
        role="group"
        aria-label="Errors"
        data-docked=""
        className="sticky bottom-0 z-10 -mx-4 flex shrink-0 items-center gap-2 border-t bg-card px-4 pt-2 pb-[calc(0.5rem+env(safe-area-inset-bottom))]"
      >
        <span className="flex-1 text-sm font-semibold text-status-failed">{errors}</span>
        <StepButtons what="error" onStep={onStep} />
      </div>
    );
  const step =
    "inline-flex h-full items-center px-1.5 text-sm transition-colors hover:bg-status-failed/10 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";
  return (
    <div
      role="group"
      aria-label="Errors"
      className="inline-flex h-7 items-center overflow-hidden rounded-md border border-status-failed/40 text-xs font-semibold text-status-failed"
    >
      <span className="px-2.5">{errors}</span>
      <span className="flex h-full border-l border-status-failed/30">
        <button
          type="button"
          aria-label="Previous error"
          className={step}
          onClick={() => {
            onStep(-1);
          }}
        >
          ‹
        </button>
        <button
          type="button"
          aria-label="Next error"
          className={step}
          onClick={() => {
            onStep(1);
          }}
        >
          ›
        </button>
      </span>
    </div>
  );
}
