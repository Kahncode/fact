import type { ReactNode } from "react";

import { StatusDot } from "@/components/ui/status-dot";
import type { Status } from "@/lib/status";
import { cn } from "@/lib/utils";

// A new project's setup steps (docs/design/components-product.md, OnboardingSteps): in order, each a row with its dot
// and title, the open one unfolded under it. The checklist ticks itself: the page says which step is done.

export type StepState = "done" | "open" | "todo";

export interface OnboardingStep {
  id: string;
  title: ReactNode;
  state: StepState;
  /** What the step shows while it is open. */
  body?: ReactNode;
  /** It shows its body done too (the runner step, whose Open project leaves once a runner connected). */
  unfolded?: boolean;
}

const DOTS: Record<StepState, Status> = { done: "passed", open: "running", todo: "queued" };
const WORDS: Record<StepState, string> = { done: "Done", open: "Now", todo: "Next" };

export function OnboardingSteps({ steps }: { steps: OnboardingStep[] }) {
  return (
    <ol className="flex flex-col gap-4">
      {steps.map((step) => (
        <li
          key={step.id}
          aria-current={step.state === "open" ? "step" : undefined}
          className="flex flex-col gap-3"
        >
          <div className="flex items-center gap-3">
            <StatusDot status={DOTS[step.state]} />
            <span className="sr-only">{WORDS[step.state]}:</span>
            <span
              className={cn("text-sm", step.state === "open" ? "font-semibold" : "text-ink-muted")}
            >
              {step.title}
            </span>
          </div>
          {(step.state === "open" || step.unfolded) && step.body && (
            <div className="flex flex-col gap-4 pl-6">{step.body}</div>
          )}
        </li>
      ))}
    </ol>
  );
}
