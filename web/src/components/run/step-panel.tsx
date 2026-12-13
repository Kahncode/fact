import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { StepOutput } from "@/components/output/step-output";
import { DetailRow } from "@/components/run/detail-row";
import { GateStep } from "@/components/run/gate-answer";
import { StepTimings } from "@/components/run/step-timings";
import { StepTasks } from "@/components/run/step-tasks";
import { RelativeTime } from "@/components/relative-time";
import { Callout } from "@/components/ui/callout";
import { CloseButton } from "@/components/ui/close-button";
import { ContentTabs } from "@/components/ui/content-tabs";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { stepState, stepStatus } from "@/lib/run-status";
import { cn } from "@/lib/utils";
import { StatusDot } from "@/components/ui/status-dot";
import { CARD } from "@/components/ui/surface";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The panel of a step attempt, opened from its node in the graph or its row in the steps table
// (docs/spec/11-ui-and-notifications.md, Run graph): one tab per attempt of its stage, each with its log and
// transcript filling the panel's height like a file in an editor, and its details (status, timings, harness and model
// asked for and what ran behind them: the harness CLI's version and the model served, when the harness reported them,
// cost, an interactive turn's phase timings and outputs) folded above them under a one-line summary; a gate also asks its question, and a step that filed
// tasks lists them.

function duration(step: Step, now: Date): string {
  const seconds = elapsedSeconds(step.started_at, step.ended_at, now);
  return seconds === null ? "—" : formatDuration(seconds);
}

function cost(step: Step): string {
  if (step.cost_usd !== null)
    return formatUsd(step.cost_usd) + (step.usage_partial ? " (cut short)" : "");
  return step.harness ? "unknown" : "—";
}

function Status({ step, now }: { step: Step; now: Date }) {
  return (
    <dl aria-label="Status" className="text-sm">
      <DetailRow term="State">
        <span className="inline-flex items-center gap-1.5">
          <StatusDot status={stepStatus(step)} />
          {stepState(step)}
        </span>
      </DetailRow>
      <DetailRow term="Executor">{step.executor}</DetailRow>
      {step.harness && (
        <DetailRow term="Harness and model">{`${step.harness} · ${step.model ?? "default"}`}</DetailRow>
      )}
      {step.harness_version && (
        <DetailRow term="Harness version">
          <span className="font-mono">{step.harness_version}</span>
        </DetailRow>
      )}
      {step.served_model && (
        <DetailRow term="Served model">
          <span className="font-mono">{step.served_model}</span>
        </DetailRow>
      )}
      <DetailRow term="Started">
        {step.started_at ? <RelativeTime value={step.started_at} /> : "Not yet"}
      </DetailRow>
      <DetailRow term="Ended">
        {step.ended_at ? <RelativeTime value={step.ended_at} /> : "—"}
      </DetailRow>
      <DetailRow term="Duration">
        <span className="font-mono">{duration(step, now)}</span>
      </DetailRow>
      <DetailRow term="Human wait">
        <span className="font-mono">{formatDuration(step.wait_seconds)}</span>
      </DetailRow>
    </dl>
  );
}

function Cost({ step }: { step: Step }) {
  return (
    <dl aria-label="Cost" className="text-sm">
      <DetailRow term="Cost">
        <span className="font-mono font-semibold">{cost(step)}</span>
      </DetailRow>
      <DetailRow term="Tokens in · out">
        <CompactNumber value={step.tokens_in} /> · <CompactNumber value={step.tokens_out} />
      </DetailRow>
      <DetailRow term="Cache read · write">
        <CompactNumber value={step.cache_read_tokens} /> ·{" "}
        <CompactNumber value={step.cache_write_tokens} />
      </DetailRow>
      {step.turns !== null && (
        <DetailRow term="Turns">
          <CompactNumber value={step.turns} />
        </DetailRow>
      )}
      {step.peak_context_tokens !== null && (
        <DetailRow term="Peak context">
          <CompactNumber value={step.peak_context_tokens} />
        </DetailRow>
      )}
    </dl>
  );
}

function Outputs({ step }: { step: Step }) {
  if (!step.outputs || Object.keys(step.outputs).length === 0) return null;
  return (
    <section aria-label="Outputs" className="flex flex-col gap-1">
      <Heading level="subsection">Outputs</Heading>
      <CopyBox
        text={JSON.stringify(step.outputs, null, 2)}
        label="Copy outputs"
        className="rounded-md bg-paper-sunken"
        scroll="max-h-96"
      >
        <pre className="overflow-x-auto p-2 text-xs">{JSON.stringify(step.outputs, null, 2)}</pre>
      </CopyBox>
    </section>
  );
}

/** A gate has no output, and a step not started yet has none so far. */
function hasOutput(step: Step): boolean {
  return step.executor !== "gate" && step.started_at !== null;
}

/** The details, folded under a summary line when the output takes the panel; open when there is no output. */
function Details({ step, now, open }: { step: Step; now: Date; open: boolean }) {
  return (
    <details open={open} className={cn(CARD, "group shrink-0 text-sm")}>
      <summary className="flex cursor-pointer items-center gap-2 px-3 py-1.5 select-none">
        <StatusDot status={stepStatus(step)} />
        <span>{stepState(step)}</span>
        <span className="font-mono text-muted-foreground">{duration(step, now)}</span>
        {cost(step) !== "—" && (
          <span className="font-mono text-muted-foreground">{`cost ${cost(step)}`}</span>
        )}
        <span className="ml-auto text-xs text-muted-foreground group-open:hidden">Details</span>
      </summary>
      <div className="grid gap-x-6 gap-y-3 border-t px-3 py-2 @2xl:grid-cols-2">
        <Status step={step} now={now} />
        <Cost step={step} />
        <StepTimings step={step} />
        <div className="@2xl:col-span-2">
          <Outputs step={step} />
        </div>
      </div>
    </details>
  );
}

/** What fact had to cut before the step got it (`inputs.warnings`, from the worker): never hidden in the inputs. */
function Warnings({ step }: { step: Step }) {
  const warnings = step.inputs?.warnings;
  if (!Array.isArray(warnings) || warnings.length === 0) return null;
  return (
    <section aria-label="Warnings" className="shrink-0">
      <Callout tone="attention">
        <Heading level="label" className="text-ink">
          Input cut before the step got it
        </Heading>
        <ul className="list-disc pl-6">
          {warnings.map((warning) => (
            <li key={String(warning)} className="break-words">
              {String(warning)}
            </li>
          ))}
        </ul>
      </Callout>
    </section>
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
      <Details step={step} now={now} open={!output} />
      <StepTasks step={step} project={project} />
      {output && <StepOutput key={step.id} step={step} steering={steering} />}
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
  const attempts = run.steps
    .filter((other) => other.stage_id === step.stage_id)
    .sort((a, b) => a.attempt - b.attempt);
  const label =
    run.manifest?.find((stage) => stage.id === step.stage_id)?.label ?? step.name ?? step.stage_id;
  return (
    // as tall as its frame (the split view's right side, or the sheet), its output scrolling inside it
    <aside aria-label={`Step ${label}`} className="flex h-full min-w-0 flex-col gap-3 p-4">
      <div className="flex shrink-0 items-start justify-between gap-2">
        <Heading level="section">{label}</Heading>
        <CloseButton label="Close the step panel" onClick={onClose} className="-mt-1 -mr-1" />
      </div>
      <ContentTabs
        label="Attempts"
        tabs={attempts.map((attempt) => ({
          id: attempt.id,
          label: `Attempt ${String(attempt.attempt)}`,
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
