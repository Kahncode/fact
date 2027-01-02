import { useLayoutEffect, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { StepOutput } from "@/components/output/step-output";
import { GateStep } from "@/components/run/gate-answer";
import { FoldedWarnings, StepDetails, Warnings } from "@/components/run/step-details";
import { hasOutput, stepCost, stepDuration } from "@/components/run/step-facts";
import { Sheet, SheetItem } from "@/components/ui/sheet";
import { StatusDot } from "@/components/ui/status-dot";
import { stepState, stepStatus, type StepRun } from "@/lib/run-status";
import { ownerOf, panelStepLabel, panelSteps } from "@/lib/folded-steps";
import { attemptsOf, stageLabels, stepDescription, stepLabel } from "@/lib/step-order";
import { useFillHeight } from "@/lib/use-fill-height";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// A step attempt on a narrow window (docs/spec/ui-runs.md, On a narrow window), full screen in the run page's place:
// what the step does, its state, time and cost, which open its details, and its attempt, which opens the others; then its output
// (`StepOutput`), which scrolls inside the page. A gate, or a step not started yet, has no output: its details show
// open. It is no container (`@container`), so a subagent's transcript always takes its parent's place.

const HEAD_BUTTON =
  "inline-flex min-h-11 items-center gap-2 rounded-md text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50";

/** `Attempt 1 of 2`, opening the stage's attempts and their checkpoints in a sheet when there are others. */
function AttemptPicker({
  run,
  step,
  now,
  onSelect,
}: {
  run: Run;
  step: Step;
  now: Date;
  onSelect: (step: Step) => void;
}) {
  const [open, setOpen] = useState(false);
  const attempts = panelSteps(run, step);
  const own = attemptsOf(run, step).length;
  const name = panelStepLabel(run, step);
  const text = ownerOf(run, step) === step ? `${name} of ${String(own)}` : name;
  if (attempts.length === 1) return <span className="text-xs text-ink-muted">{text}</span>;
  const close = () => {
    setOpen(false);
  };
  return (
    <>
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        className={cn(HEAD_BUTTON, "text-ink-muted")}
        onClick={() => {
          setOpen(true);
        }}
      >
        {text}
        <Icon name="picker" />
      </button>
      <Sheet open={open} onClose={close} label="Attempts">
        {attempts.map((attempt) => (
          <SheetItem
            key={attempt.id}
            current={attempt.id === step.id}
            count={
              <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                <StatusDot status={stepStatus(attempt, run)} />
                {stepState(attempt, run)}
                <span className="font-mono">{stepDuration(attempt, now)}</span>
              </span>
            }
            onClick={() => {
              close();
              onSelect(attempt);
            }}
          >
            {panelStepLabel(run, attempt)}
          </SheetItem>
        ))}
      </Sheet>
    </>
  );
}

/** The attempt's state, time and cost; a button opening its details when they are folded. */
function Summary({
  run,
  step,
  now,
  open,
  onToggle,
}: {
  run: StepRun;
  step: Step;
  now: Date;
  open: boolean;
  /** None when the details show anyway. */
  onToggle: (() => void) | undefined;
}) {
  const cost = stepCost(step);
  const line = (
    <>
      <StatusDot status={stepStatus(step, run)} />
      <span>{stepState(step, run)}</span>
      <span className="font-mono text-ink-muted">
        {stepDuration(step, now)}
        {cost !== "—" && ` · ${cost === "unknown" ? "cost unknown" : cost}`}
      </span>
    </>
  );
  if (!onToggle) return <p className={HEAD_BUTTON}>{line}</p>;
  return (
    <button type="button" aria-expanded={open} className={HEAD_BUTTON} onClick={onToggle}>
      {line}
      <span className="sr-only">Details</span>
      <Icon
        name="more"
        className={cn("text-ink-muted transition-transform", open && "rotate-90")}
      />
    </button>
  );
}

/** What the page shows over its output, or alone: a gate's card, what was cut. */
function Above({ run, step, project }: { run: Run; step: Step; project: string | undefined }) {
  return (
    <>
      {step.executor === "gate" && <GateStep run={run} step={step} project={project} />}
      <Warnings step={step} />
      <FoldedWarnings run={run} step={step} />
    </>
  );
}

export function StepPage({
  run,
  step,
  now,
  project,
  steering,
  onSelect,
}: {
  run: Run;
  step: Step;
  now: Date;
  project?: string | undefined;
  /** Add instruction's instructions as the run's status lists them, live (`WorkflowStatus.steering`). */
  steering?: readonly Schemas["SteeringStatus"][] | undefined;
  onSelect: (step: Step) => void;
}) {
  // it opens at its top, wherever the run's page was scrolled: before the height is measured from there
  useLayoutEffect(() => {
    document.documentElement.scrollTop = 0;
  }, []);
  const [ref, height] = useFillHeight<HTMLElement>(0);
  const [open, setOpen] = useState(false);
  const owner = ownerOf(run, step);
  const label = stepLabel(owner, stageLabels(run));
  const description = stepDescription(run, owner);
  const output = hasOutput(step);
  const above: ReactNode = <Above run={run} step={step} project={project} />;
  return (
    <main ref={ref} aria-label={`Step ${label}`} style={{ height }} className="flex flex-col">
      {description && (
        <p className="shrink-0 px-4 pt-3 text-sm text-muted-foreground">{description}</p>
      )}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-x-4 px-4 pt-1">
        <Summary
          run={run}
          step={step}
          now={now}
          open={open}
          onToggle={
            output
              ? () => {
                  setOpen(!open);
                }
              : undefined
          }
        />
        <AttemptPicker run={run} step={step} now={now} onSelect={onSelect} />
      </div>
      {output && open && (
        <section
          aria-label="Details"
          className="max-h-1/2 shrink-0 overflow-y-auto border-b px-4 pb-3"
        >
          <StepDetails run={run} step={step} now={now} />
        </section>
      )}
      {output ? (
        <StepOutput
          key={step.id}
          step={step}
          project={project}
          steering={steering}
          above={above}
          filesDeleted={Boolean(run.files_deleted_at)}
        />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pb-4">
          {above}
          <StepDetails run={run} step={step} now={now} />
        </div>
      )}
    </main>
  );
}
