import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status-dot";
import { formatDuration } from "@/lib/format";
import type { ActionOutcome, ActionStep } from "@/lib/session-action";
import { useSessionCopy } from "@/lib/session-variant";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";

// An action of the person's as a row of the conversation (docs/spec/ui-chats.md, Actions in the conversation; DESIGN.md,
// Components: Action row): Commit plan, Open PR, a gate's Send answer, from the click. Its heading says how it stands
// (running, failed, done, in the variant's words), then its steps as they happen: one that passed with what it did and
// its link, the running one with its seconds and what it waits on, those to come in grey, and the failed one with why.
// A failure offers Try again while the session may retry it.

/** "Pushed 1 spec file", from the step's "pushed 1 spec file". */
function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function Seconds({ since }: { since: string }) {
  const now = useNow();
  return (
    <span className="font-mono text-xs text-muted-foreground tabular-nums">
      {formatDuration((now.getTime() - Date.parse(since)) / 1000)}
    </span>
  );
}

function StepRow({ step, detail, said }: { step: ActionStep; detail: ReactNode; said: ReactNode }) {
  const words = step.result && step.state !== "running" ? sentence(step.result) : step.label;
  const text = step.url ? (
    <a href={step.url} target="_blank" rel="noreferrer" className="text-sage-ink hover:underline">
      {words}
    </a>
  ) : (
    words
  );
  if (step.state === "failed") {
    return (
      <li className="flex items-start gap-2">
        <Icon name="failed" className="mt-0.5 size-3.5 text-status-failed" />
        <span>{step.error ?? `${step.label} failed`}</span>
      </li>
    );
  }
  if (step.state === "running") {
    return (
      <li className="flex items-start gap-2 font-medium">
        <StatusDot status="running" size={8} pulse className="mx-[3px] mt-1.5" />
        <span className="flex flex-wrap items-baseline gap-x-2">
          {step.label}
          {step.started_at && <Seconds since={step.started_at} />}
          {step.result && (
            <span className="text-xs font-normal text-muted-foreground">{step.result}</span>
          )}
        </span>
      </li>
    );
  }
  if (step.state === "pending") {
    return (
      <li className="flex items-start gap-2 text-muted-foreground">
        <span className="mx-[3px] mt-1.5 size-2 shrink-0 rounded-full border border-ink-muted" />
        {step.label}
      </li>
    );
  }
  return (
    <li
      className={cn("flex items-start gap-2", step.state === "skipped" && "text-muted-foreground")}
    >
      <Icon name="passed" className="mt-0.5 size-3.5 text-status-passed" />
      <span className="flex flex-col gap-0.5">
        <span>{said ?? text}</span>
        {detail}
      </span>
    </li>
  );
}

export function ActionRow({
  outcome,
  heading: named,
  steps,
  words,
  error,
  onRetry,
  retrying = false,
  detail,
}: {
  outcome: ActionOutcome;
  /** Its name, when the variant's words do not say it: an ending of a chat on results. */
  heading?: string | undefined;
  steps: readonly ActionStep[];
  /** What its passed step says instead of its label: a line with a link within fact. */
  words?: ReactNode;
  /** Why it failed, when no step says it (a refusal before its first step). */
  error?: string | undefined;
  /** Try again, while the session may retry it. */
  onRetry?: (() => void) | undefined;
  retrying?: boolean | undefined;
  /** What a passed step made, under it, by its id (Commit plan's `tasks`, each linked). */
  detail?: Partial<Record<string, ReactNode>> | undefined;
}) {
  const copy = useSessionCopy();
  const heading =
    named ?? { running: copy.committing, failed: copy.commitFailed, done: copy.committed }[outcome];
  const said = steps.some((step) => step.state === "failed");
  return (
    <li
      aria-label={heading}
      className="flex max-w-[72ch] flex-col gap-2 rounded-md border bg-card p-3 text-sm"
    >
      <div className="flex min-h-6 items-center gap-2">
        {outcome === "running" && <StatusDot status="running" size={8} pulse className="mx-1" />}
        {outcome === "failed" && <Icon name="failed" className="text-status-failed" />}
        {outcome === "done" && <Icon name="done" className="text-status-passed" />}
        <b className="font-semibold">{heading}</b>
        {onRetry && outcome === "failed" && (
          <Button
            writes
            size="sm"
            variant="secondary"
            className="ml-auto"
            pending={retrying}
            onClick={onRetry}
          >
            <Icon name="retry" />
            Try again
          </Button>
        )}
      </div>
      {(steps.length > 0 || (outcome === "failed" && !said && error)) && (
        <ol className="flex flex-col gap-1">
          {steps.map((step) => (
            <StepRow key={step.step_id} step={step} detail={detail?.[step.step_id]} said={words} />
          ))}
          {outcome === "failed" && !said && error && (
            <li role="alert" className="flex items-start gap-2">
              <Icon name="failed" className="mt-0.5 size-3.5 text-status-failed" />
              <span>{error}</span>
            </li>
          )}
        </ol>
      )}
    </li>
  );
}
