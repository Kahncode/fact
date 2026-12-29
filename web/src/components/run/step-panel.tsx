import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { GateStep } from "@/components/run/gate-answer";
import { FoldedWarnings, StepDetails, Warnings } from "@/components/run/step-details";
import { hasOutput, stepCost, stepDuration } from "@/components/run/step-facts";
import { CloseButton } from "@/components/ui/close-button";
import { ContentTabs } from "@/components/ui/content-tabs";
import { Heading } from "@/components/ui/heading";
import { stepState, stepStatus } from "@/lib/run-status";
import { ownerOf, panelStepLabel, panelSteps } from "@/lib/folded-steps";
import { stageLabels, stepDescription, stepLabel } from "@/lib/step-order";
import { cn } from "@/lib/utils";
import { StatusDot } from "@/components/ui/status-dot";
import { CARD } from "@/components/ui/surface";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The panel of a step attempt, opened from its node in the graph or its row in the steps table
// (docs/spec/ui-runs.md, Run graph): one tab per attempt of its stage, and one per checkpoint after it, each with its log
// and transcript filling the panel's height like a file in an editor, and its details (`StepDetails`) folded above them
// under a one-line summary; a gate also asks its question. A narrow window
// shows the step on a page of its own instead (`StepPage`).

/** The details, folded under a summary line when the output takes the panel; open when there is no output. */
function Details({
  run,
  step,
  now,
  open,
}: {
  run: Pick<Run, "paused">;
  step: Step;
  now: Date;
  open: boolean;
}) {
  return (
    <details open={open} className={cn(CARD, "group shrink-0 text-sm")}>
      <summary className="flex cursor-pointer items-center gap-2 px-3 py-1.5 select-none">
        <StatusDot status={stepStatus(step, run)} />
        <span>{stepState(step, run)}</span>
        <span className="font-mono text-muted-foreground">{stepDuration(step, now)}</span>
        {stepCost(step) !== "—" && (
          <span className="font-mono text-muted-foreground">{`cost ${stepCost(step)}`}</span>
        )}
        <span className="ml-auto text-xs text-muted-foreground group-open:hidden">Details</span>
      </summary>
      <div className="border-t px-3 py-2">
        <StepDetails run={run} step={step} now={now} />
      </div>
    </details>
  );
}

function Attempt({
  run,
  step,
  now,
  project,
  steering,
}: {
  run: Run;
  step: Step;
  now: Date;
  project: string | undefined;
  steering: readonly Schemas["SteeringStatus"][] | undefined;
}) {
  const output = hasOutput(step);
  return (
    <div className={cn("flex min-h-0 flex-1 flex-col gap-3", !output && "overflow-y-auto")}>
      {step.executor === "gate" && <GateStep run={run} step={step} project={project} />}
      <Warnings step={step} />
      <FoldedWarnings run={run} step={step} />
      <Details run={run} step={step} now={now} open={!output} />
      {output && (
        <StepOutput
          key={step.id}
          step={step}
          project={project}
          steering={steering}
          filesDeleted={Boolean(run.files_deleted_at)}
        />
      )}
    </div>
  );
}

export function StepPanel({
  run,
  step,
  now,
  project,
  steering,
  onSelect,
  onClose,
}: {
  run: Run;
  step: Step;
  now: Date;
  /** The run's project, when the page knows it. */
  project?: string | undefined;
  /** Add instruction's instructions as the run's status lists them, live (`WorkflowStatus.steering`). */
  steering?: readonly Schemas["SteeringStatus"][] | undefined;
  onSelect: (step: Step) => void;
  onClose: () => void;
}) {
  const attempts = panelSteps(run, step);
  const owner = ownerOf(run, step);
  const label = stepLabel(owner, stageLabels(run));
  const description = stepDescription(run, owner);
  return (
    // as tall as its frame (the split view's right side, or the sheet), its output scrolling inside it
    <aside aria-label={`Step ${label}`} className="flex h-full min-w-0 flex-col gap-3 p-4">
      <div className="flex shrink-0 items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col">
          <Heading level="section">{label}</Heading>
          {description && <p className="text-sm text-muted-foreground">{description}</p>}
        </div>
        <CloseButton label="Close the step panel" onClick={onClose} className="-mt-1 -mr-1" />
      </div>
      <ContentTabs
        label="Attempts"
        tabs={attempts.map((attempt) => ({
          id: attempt.id,
          label: panelStepLabel(run, attempt),
        }))}
        value={step.id}
        onChange={(id) => {
          const attempt = attempts.find((other) => other.id === id);
          if (attempt) onSelect(attempt);
        }}
        tabId={(id) => `tab-${id}`}
        panelId={(id) => `attempt-${id}`}
      />
      <div
        role="tabpanel"
        id={`attempt-${step.id}`}
        aria-labelledby={`tab-${step.id}`}
        className="flex min-h-0 flex-1 flex-col"
      >
        <Attempt run={run} step={step} now={now} project={project} steering={steering} />
      </div>
    </aside>
  );
}
