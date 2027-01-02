import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { Empty } from "@/components/states";
import { StatusDot } from "@/components/ui/status-dot";
import { CARD } from "@/components/ui/surface";
import { foldedWarnings, shownSteps } from "@/lib/folded-steps";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { STEP_EXECUTOR_ICONS } from "@/lib/icons";
import { stepState, stepStatus, type StepRun } from "@/lib/run-status";
import { failedPart, inOrder, stageLabels, stepLabel } from "@/lib/step-order";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The run's steps on a narrow window (docs/spec/ui-runs.md, On a narrow window): the steps table's rows as a list, one
// per attempt in the order they ran, each with its state, time, cost, attempt number and how much failed. The whole row
// opens the step.

function Row({
  run,
  step,
  label,
  warnings,
  now,
  onSelect,
}: {
  run: StepRun;
  step: Step;
  label: string;
  /** What the steps folded into it warned of. */
  warnings: readonly string[];
  now: Date;
  onSelect: (step: Step) => void;
}) {
  const seconds = elapsedSeconds(step.started_at, step.ended_at, now);
  const failed = failedPart(step);
  const status = stepStatus(step, run);
  return (
    <li>
      <button
        type="button"
        data-step={step.id}
        onClick={() => {
          onSelect(step);
        }}
        className="flex min-h-13 w-full items-center gap-3 px-3 py-2 text-left text-sm outline-none hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        <Icon name={STEP_EXECUTOR_ICONS[step.executor]} className="text-ink-muted" />
        <span className="min-w-0 flex-1">
          <span className="block font-medium wrap-anywhere">{label}</span>
          <span className="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground">
            <span
              className={cn(
                "inline-flex items-center gap-1.5",
                status === "failed" && "text-status-failed",
              )}
            >
              <StatusDot status={status} />
              {stepState(step, run)}
            </span>
            {seconds !== null && <span className="font-mono">{formatDuration(seconds)}</span>}
            {step.cost_usd !== null && (
              <span className="font-mono">{formatUsd(step.cost_usd)}</span>
            )}
            {step.attempt > 1 && <span>attempt {step.attempt}</span>}
            {warnings.length > 0 && <span className="text-foreground">A step after it warned</span>}
            {failed && <span className="text-status-failed">{failed}</span>}
          </span>
        </span>
        <Icon name="more" className="text-ink-muted" />
      </button>
    </li>
  );
}

export function StepsList({
  run,
  now,
  onSelect,
}: {
  run: Pick<Run, "steps" | "manifest" | "outcome" | "end" | "paused">;
  now: Date;
  onSelect: (step: Step) => void;
}) {
  const steps = shownSteps(run);
  if (steps.length === 0) return <Empty title="No steps yet" sketch="boat" size="small" />;
  const labels = stageLabels(run);
  return (
    <ul aria-label="Steps" className={cn(CARD, "divide-y")}>
      {inOrder(steps).map((step) => (
        <Row
          key={step.id}
          run={run}
          step={step}
          label={stepLabel(step, labels)}
          warnings={foldedWarnings(run, step)}
          now={now}
          onSelect={onSelect}
        />
      ))}
    </ul>
  );
}
