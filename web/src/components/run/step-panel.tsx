import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { GateStep } from "@/components/run/gate-answer";
import { RelativeTime } from "@/components/relative-time";
import { CloseButton } from "@/components/ui/close-button";
import { CopyBox } from "@/components/ui/copy-button";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { stepState, stepTone } from "@/lib/run-status";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The panel of a step attempt, opened from its node in the graph or its row in the steps table
// (docs/spec/11-ui-and-notifications.md, Run graph): one tab per attempt of its stage, each with its log and
// transcript filling the panel's height like a file in an editor, and its details (status, timings, harness and model,
// cost and outputs) folded above them under a one-line summary; a gate also asks its question.

const count = new Intl.NumberFormat("en-US");

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-dashed py-1">
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="text-right">{children}</dd>
    </div>
  );
}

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
      <Row term="State">
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className={cn("size-2.5 rounded-full", stepTone(step))} />
          {stepState(step)}
        </span>
      </Row>
      <Row term="Kind">{step.kind}</Row>
      {step.harness && (
        <Row term="Harness and model">{`${step.harness} · ${step.model ?? "default"}`}</Row>
      )}
      <Row term="Started">
        {step.started_at ? <RelativeTime value={step.started_at} /> : "Not yet"}
      </Row>
      <Row term="Ended">{step.ended_at ? <RelativeTime value={step.ended_at} /> : "—"}</Row>
      <Row term="Duration">
        <span className="font-mono">{duration(step, now)}</span>
      </Row>
      <Row term="Human wait">
        <span className="font-mono">{formatDuration(step.wait_seconds)}</span>
      </Row>
    </dl>
  );
}

function Cost({ step }: { step: Step }) {
  return (
    <dl aria-label="Cost" className="text-sm">
      <Row term="Cost">
        <span className="font-mono font-semibold">{cost(step)}</span>
      </Row>
      <Row term="Tokens in · out">{`${count.format(step.tokens_in)} · ${count.format(step.tokens_out)}`}</Row>
      <Row term="Cache read · write">
        {`${count.format(step.cache_read_tokens)} · ${count.format(step.cache_write_tokens)}`}
      </Row>
      {step.turns !== null && <Row term="Turns">{count.format(step.turns)}</Row>}
      {step.peak_context_tokens !== null && (
        <Row term="Peak context">{count.format(step.peak_context_tokens)}</Row>
      )}
    </dl>
  );
}

function Outputs({ step }: { step: Step }) {
  if (!step.outputs || Object.keys(step.outputs).length === 0) return null;
  return (
    <section aria-label="Outputs" className="flex flex-col gap-1">
      <h3 className="text-base font-semibold">Outputs</h3>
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
  return step.kind !== "gate" && step.started_at !== null;
}

/** The details, folded under a summary line when the output takes the panel; open when there is no output. */
function Details({ step, now, open }: { step: Step; now: Date; open: boolean }) {
  return (
    <details open={open} className="group shrink-0 rounded-md border bg-paper-raised text-sm">
      <summary className="flex cursor-pointer items-center gap-2 px-3 py-1.5 select-none">
        <span aria-hidden="true" className={cn("size-2.5 rounded-full", stepTone(step))} />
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
    <section
      aria-label="Warnings"
      className="shrink-0 rounded-md border border-status-waiting/50 bg-status-waiting/15 px-3 py-2 text-sm"
    >
      <h3 className="font-semibold">Input cut before the step got it</h3>
      <ul className="list-disc pl-5">
        {warnings.map((warning) => (
          <li key={String(warning)} className="break-words">
            {String(warning)}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Attempt({
  run,
  step,
  now,
  project,
}: {
  run: Run;
  step: Step;
  now: Date;
  project: string | undefined;
}) {
  const output = hasOutput(step);
  return (
    <div className={cn("flex min-h-0 flex-1 flex-col gap-3", !output && "overflow-y-auto")}>
      {step.kind === "gate" && <GateStep run={run} step={step} project={project} />}
      <Warnings step={step} />
      <Details step={step} now={now} open={!output} />
      {output && <StepOutput key={step.id} step={step} />}
    </div>
  );
}

function Tabs({
  attempts,
  step,
  onSelect,
}: {
  attempts: Step[];
  step: Step;
  onSelect: (step: Step) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label="Attempts"
      className="flex shrink-0 flex-wrap gap-1 border-b pb-2"
    >
      {attempts.map((attempt) => (
        <button
          key={attempt.id}
          type="button"
          role="tab"
          id={`tab-${attempt.id}`}
          aria-selected={attempt.id === step.id}
          aria-controls={`attempt-${attempt.id}`}
          onClick={() => {
            onSelect(attempt);
          }}
          className={cn(
            "rounded-md px-2 py-1 text-sm hover:bg-accent",
            attempt.id === step.id && "bg-paper-sunken font-semibold",
          )}
        >
          Attempt {attempt.attempt}
        </button>
      ))}
    </div>
  );
}

export function StepPanel({
  run,
  step,
  now,
  project,
  onSelect,
  onClose,
}: {
  run: Run;
  step: Step;
  now: Date;
  /** The run's project, when the page knows it. */
  project?: string | undefined;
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
        <h2 className="text-xl font-semibold">{label}</h2>
        <CloseButton label="Close the step panel" onClick={onClose} className="-mt-1 -mr-1" />
      </div>
      <Tabs attempts={attempts} step={step} onSelect={onSelect} />
      <div
        role="tabpanel"
        id={`attempt-${step.id}`}
        aria-labelledby={`tab-${step.id}`}
        className="flex min-h-0 flex-1 flex-col"
      >
        <Attempt run={run} step={step} now={now} project={project} />
      </div>
    </aside>
  );
}
