import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { GateAnswer } from "@/components/run/gate-answer";
import { RelativeTime } from "@/components/relative-time";
import { Button } from "@/components/ui/button";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { stepState, stepTone } from "@/lib/run-status";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The side panel of a step attempt, opened from its node in the graph or its row in the steps table
// (docs/spec/11-ui-and-notifications.md, Run graph): one tab per attempt of its stage, each with its log and
// transcript, status, timings, harness and model, cost and outputs; a gate also asks its question.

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
      <pre className="max-h-64 overflow-auto rounded-md bg-paper-sunken p-2 text-xs">
        {JSON.stringify(step.outputs, null, 2)}
      </pre>
    </section>
  );
}

/** A gate has no output, and a step not started yet has none so far. */
function hasOutput(step: Step): boolean {
  return step.kind !== "gate" && step.started_at !== null;
}

function Attempt({
  run,
  step,
  now,
  onPaneChange,
}: {
  run: Run;
  step: Step;
  now: Date;
  onPaneChange: (open: boolean) => void;
}) {
  return (
    <div className="flex flex-col gap-4">
      {step.kind === "gate" && <GateAnswer runId={run.id} step={step} />}
      {hasOutput(step) && <StepOutput key={step.id} step={step} onPaneChange={onPaneChange} />}
      <Status step={step} now={now} />
      <Cost step={step} />
      <Outputs step={step} />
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
    <div role="tablist" aria-label="Attempts" className="flex flex-wrap gap-1 border-b pb-2">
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
  onSelect,
  onClose,
}: {
  run: Run;
  step: Step;
  now: Date;
  onSelect: (step: Step) => void;
  onClose: () => void;
}) {
  const attempts = run.steps
    .filter((other) => other.stage_id === step.stage_id)
    .sort((a, b) => a.attempt - b.attempt);
  // the attempt whose subagent transcript is open beside its parent's, which needs a wider panel
  const [wideFor, setWideFor] = useState<string>();
  const wide = wideFor === step.id;
  const label =
    run.manifest?.find((stage) => stage.id === step.stage_id)?.label ?? step.name ?? step.stage_id;
  return (
    <aside
      aria-label={`Step ${label}`}
      className={cn(
        // a side pane beside the graph from 1280 px (under it below), kept in view while the page scrolls
        "flex w-full min-w-0 flex-col gap-3 rounded-md border bg-card p-4",
        "xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-y-auto",
        wide ? "xl:w-[64vw]" : "xl:w-[max(560px,40vw)]",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-xl font-semibold">{label}</h2>
        <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close the step panel">
          Close
        </Button>
      </div>
      <Tabs attempts={attempts} step={step} onSelect={onSelect} />
      <div role="tabpanel" id={`attempt-${step.id}`} aria-labelledby={`tab-${step.id}`}>
        <Attempt
          run={run}
          step={step}
          now={now}
          onPaneChange={(open) => {
            setWideFor(open ? step.id : undefined);
          }}
        />
      </div>
    </aside>
  );
}
