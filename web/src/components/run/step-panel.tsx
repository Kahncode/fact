import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { GateAnswer } from "@/components/run/gate-answer";
import { RelativeTime } from "@/components/relative-time";
import { Button } from "@/components/ui/button";
import { formatDuration, formatUsd } from "@/lib/format";
import { stepState, stepTone } from "@/lib/run-status";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The side panel of a timeline bar (docs/spec/11-ui-and-notifications.md, Run graph): one tab per attempt of its
// stage, each with its status, timings, harness and model, cost, outputs and links; a gate also asks its question.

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
  if (!step.started_at) return "—";
  const end = step.ended_at ? new Date(step.ended_at) : now;
  return formatDuration((end.getTime() - new Date(step.started_at).getTime()) / 1000);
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

function Links({ step }: { step: Step }) {
  const links = [
    ["Log", step.log_ref],
    ["Transcript", step.transcript_ref],
  ].filter((link): link is [string, string] => Boolean(link[1]));
  if (links.length === 0) return null;
  // The output viewer (live log and transcript) goes here; until then, the files themselves.
  return (
    <ul aria-label="Links" className="flex gap-3 text-sm">
      {links.map(([name, ref]) => (
        <li key={name}>
          <a
            href={`/api/v1/artifacts/${ref}`}
            target="_blank"
            rel="noreferrer"
            className="text-sage-ink hover:underline"
          >
            {name}
          </a>
        </li>
      ))}
    </ul>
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

function Attempt({ run, step, now }: { run: Run; step: Step; now: Date }) {
  return (
    <div className="flex flex-col gap-4">
      {step.kind === "gate" && <GateAnswer runId={run.id} step={step} />}
      <Status step={step} now={now} />
      <Cost step={step} />
      <Links step={step} />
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
  const label =
    run.manifest?.find((stage) => stage.id === step.stage_id)?.label ?? step.name ?? step.stage_id;
  return (
    <aside
      aria-label={`Step ${label}`}
      className="fixed inset-y-0 right-0 z-20 flex w-full max-w-md flex-col gap-3 overflow-y-auto border-l bg-card p-4 shadow-lg"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-xl font-semibold">{label}</h2>
        <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close the step panel">
          Close
        </Button>
      </div>
      <Tabs attempts={attempts} step={step} onSelect={onSelect} />
      <div role="tabpanel" id={`attempt-${step.id}`} aria-labelledby={`tab-${step.id}`}>
        <Attempt run={run} step={step} now={now} />
      </div>
    </aside>
  );
}
