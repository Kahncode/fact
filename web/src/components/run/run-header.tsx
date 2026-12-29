import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { DetailHeader, Figure } from "@/components/detail-header";
import { Callout } from "@/components/ui/callout";
import { Icon } from "@/components/icons";
import { PullRequestLink, TaskLink } from "@/components/links";
import { StatusChip } from "@/components/ui/chip";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { MERGE_REVIEW_LABELS, mergeReviewOf } from "@/lib/merge-review";
import { runState, runStatus } from "@/lib/run-status";
import { LinkifiedText } from "@/components/linkified-text";
import { waitReason } from "@/lib/run-wait";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

// The top of the run page (`DetailHeader`, as a task's page), outcome and outputs first: the task (`TaskLink`), how
// the run ended or where it is and why it waits, its duration and cost, and what it produced (a change set's PRs, a
// deployment's URL, and beside a merged change set's PRs whether it was auto merged or had a human review); its actions
// at the right, what they open under it. Its link to Temporal is in its details.

function Deployments({ outputs }: { outputs: Run["outputs"] }) {
  const deployed = (outputs ?? []).filter(
    (output) => output.output_type === "deployment" && output.url,
  );
  if (deployed.length === 0) return null;
  return (
    <ul aria-label="Deployments" className="flex flex-wrap gap-2 text-sm">
      {deployed.map((output) => (
        <li key={output.key}>
          <a
            href={output.url ?? undefined}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-sage-ink hover:underline"
          >
            {output.key}
            <Icon name="external" className="size-3.5" />
          </a>
        </li>
      ))}
    </ul>
  );
}

function Outcome({ run, live }: { run: Run; live: Live | undefined }) {
  const reason = waitReason(run, live);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatusChip status={runStatus(run)}>{runState(run)}</StatusChip>
      {reason && (
        <Callout
          tone={run.paused ? "neutral" : "attention"}
          {...(run.paused && { icon: "held" })}
          role="status"
          className="py-1"
        >
          <LinkifiedText text={reason} />
        </Callout>
      )}
    </div>
  );
}

export function RunHeader({
  run,
  live,
  project,
  now,
  actions,
  second,
  more,
  below,
}: {
  run: Run;
  live: Live | undefined;
  project: string | undefined;
  now: Date;
  /** The run's main action, at the header's right, `second` and `more` (`DetailHeader`). */
  actions?: ReactNode;
  second?: ReactNode;
  more?: ReactNode;
  /** What they open, under the header. */
  below?: ReactNode;
}) {
  const total = elapsedSeconds(run.started_at, run.ended_at, now);
  const prs = run.prs ?? [];
  const repos = new Set(prs.map((pr) => pr.repo));
  const review = mergeReviewOf(prs);
  return (
    <DetailHeader
      above={<TaskLink project={project} taskKey={run.task_key} url={run.task_url} />}
      title={run.task_title ?? `Run ${run.workflow_id}`}
      actions={actions}
      second={second}
      more={more}
      below={below}
      facts={
        <>
          <Outcome run={run} live={live} />
          <Figure label="Duration" icon="time">
            {total === null ? "—" : formatDuration(total)}
          </Figure>
          <Figure label="Total cost" icon="cost">
            {formatUsd(run.cost_usd)}
            {run.cost_unknown_steps > 0 && <span className="text-muted-foreground">+?</span>}
          </Figure>
          {prs.length > 0 && (
            <ul aria-label="Pull requests" className="flex flex-wrap items-center gap-3">
              {prs.map((pr) => (
                <li key={pr.url} className={cn(CARD, "px-2 py-1")}>
                  <PullRequestLink pr={pr} withRepo={repos.size > 1} />
                </li>
              ))}
              {review && (
                <li aria-label="How it merged" className="text-sm text-ink-muted">
                  {MERGE_REVIEW_LABELS[review]}
                </li>
              )}
            </ul>
          )}
          <Deployments outputs={run.outputs} />
        </>
      }
    />
  );
}
