import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Fragment, useState } from "react";

import type { Schemas } from "@/api/client";
import { comparisonQuery, useAnalyzeComparison, useStopComparison } from "@/api/comparison-queries";
import { DetailHeader } from "@/components/detail-header";
import { Icon } from "@/components/icons";
import { AnalyzeComparison } from "@/components/improve/analyze-comparison";
import { ComparisonChip, RunsDone } from "@/components/improve/comparison-parts";
import { ComparisonReport } from "@/components/improve/comparison-report";
import { ComparisonByTask, ComparisonResult } from "@/components/improve/comparison-result";
import { ComparisonRuns } from "@/components/improve/comparison-runs";
import { ImproveNav } from "@/components/improve/improve-nav";
import { StopButton, StopDialog, StopError } from "@/components/improve/stop-comparison";
import { Page } from "@/components/page";
import { WhyOff } from "@/components/plan/session-actions";
import { ResultsChatButton } from "@/components/results-chat/results-chat-button";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { counted, isGoing, isHalted } from "@/lib/comparisons";
import { formatUsd } from "@/lib/format";
import { DEFAULT_ARM } from "@/lib/improve";
import { useNarrowFrame } from "@/lib/narrow";

// A comparison's page (docs/spec/benchmarks.md, The Comparisons view), `improve/comparisons/<id>`: how far it is and why
// it waits, Chat, Stop comparison while it goes, Compare again once it ended and Analyze when it ended before its last run, then its result, its report, the same per
// task and its runs.

type Comparison = Schemas["ComparisonOut"];

/** "sonnet and haiku against default". */
function Title({ variants }: { variants: readonly string[] }) {
  return (
    <>
      {variants.map((variant, index) => (
        <Fragment key={variant}>
          {index > 0 && (index === variants.length - 1 ? " and " : ", ")}
          <span className="font-mono">{variant}</span>
        </Fragment>
      ))}{" "}
      against <span className="font-mono">{DEFAULT_ARM}</span>
    </>
  );
}

function Facts({ comparison }: { comparison: Comparison }) {
  const going = isGoing(comparison);
  return (
    <>
      <ComparisonChip state={comparison.state} />
      <span className="text-sm text-ink-muted">
        <RunsDone comparison={comparison} /> runs done
      </span>
      <span className="text-sm text-ink-muted">
        {counted(comparison.tasks.length, "task")}, {counted(comparison.runs_each, "run")} each
      </span>
      {comparison.cost_usd > 0 && (
        <span className="text-sm text-ink-muted">
          <span className="font-mono">{formatUsd(comparison.cost_usd)}</span>
          {going && " so far"}
        </span>
      )}
      <span className="text-sm text-ink-muted">
        Started {comparison.started_by && `by ${comparison.started_by} `}
        <RelativeTime value={comparison.started_at} />
        {comparison.stopped_by && `, stopped by ${comparison.stopped_by}`}
      </span>
    </>
  );
}

/** How many ready tasks wait too; the API's count stops at the first few (`more_ready`). */
function readyText({ ready_tasks: ready, more_ready: more }: Comparison): string {
  if (more) return `${String(ready)} or more ready tasks wait`;
  return `${counted(ready, "ready task")} ${ready === 1 ? "waits" : "wait"}`;
}

/** What a waiting comparison waits for. */
function waitText(comparison: Comparison): string {
  switch (comparison.waits_for) {
    case "paused":
      return "The project is paused: its runs start once it is resumed.";
    case "ready_tasks":
      return `${readyText(comparison)} too, and every 4th start goes to a background run.`;
    case "background_runs":
      return "Another background run goes, and its own come after it.";
    default:
      return "Its next run starts as soon as a slot is free.";
  }
}

/** Why it waits, why it ended early, or that it can no longer be compared again. */
function Note({ comparison }: { comparison: Comparison }) {
  const { state, ahead } = comparison;
  if (state === "waiting")
    return (
      <Callout icon="time" role="status">
        <strong>Waiting for a turn.</strong> {waitText(comparison)}
        {ahead > 0 &&
          ` ${counted(ahead, "comparison")} ${ahead === 1 ? "is" : "are"} ahead of this one.`}
      </Callout>
    );
  if (state === "ended_early")
    return (
      <Callout tone="attention" icon="info">
        <strong>Ended early</strong>: {comparison.end_reason ?? "Its variants can no longer run."}{" "}
        What ran is kept.
      </Callout>
    );
  if (state !== "running" && !comparison.declared)
    return (
      <Callout>
        The experiment has ended: the project no longer declares{" "}
        <span className="font-mono">{comparison.experiment}</span> with these variants. This
        comparison is kept with its runs.
      </Callout>
    );
  return null;
}

/** Why it cannot be compared again; undefined when it can. */
function whyNotAgain({ declared, task_results: tasks }: Comparison): string | undefined {
  if (!declared) return "The project no longer declares its experiment or one of its variants.";
  if (tasks.some((task) => task.deleted)) return "One of its benchmark tasks was deleted.";
  return undefined;
}

function CompareAgain({ project, comparison }: { project: string; comparison: Comparison }) {
  const navigate = useNavigate();
  const why = whyNotAgain(comparison);
  return (
    <WhyOff why={why}>
      <Button
        writes
        variant="secondary"
        disabled={why !== undefined}
        onClick={() =>
          void navigate({
            to: "/projects/$project/improve/new-comparison",
            params: { project },
            search: { from: comparison.id },
          })
        }
      >
        <Icon name="compare" />
        Compare again
      </Button>
    </WhyOff>
  );
}

function Header({ project, comparison }: { project: string; comparison: Comparison }) {
  const stop = useStopComparison(project);
  const analyze = useAnalyzeComparison(project, comparison.id);
  const [asking, setAsking] = useState(false);
  const going = isGoing(comparison);
  const chat = (
    <ResultsChatButton
      project={project}
      about={{ subject: "comparison", name: String(comparison.id) }}
    />
  );
  return (
    <DetailHeader
      above={
        <span className="text-sm text-ink-muted">
          Comparison of experiment{" "}
          <Link
            to="/projects/$project/improve/experiments/$name"
            params={{ project, name: comparison.experiment }}
            className="font-mono text-sage-ink hover:underline"
          >
            {comparison.experiment}
          </Link>
        </span>
      }
      title={<Title variants={comparison.variants} />}
      facts={<Facts comparison={comparison} />}
      actions={
        isHalted(comparison) ? (
          <AnalyzeComparison project={project} comparison={comparison} analyze={analyze} />
        ) : (
          chat
        )
      }
      more={
        going ? (
          <StopButton
            onAsk={() => {
              setAsking(true);
            }}
          />
        ) : (
          <>
            {isHalted(comparison) && chat}
            <CompareAgain project={project} comparison={comparison} />
          </>
        )
      }
      below={
        <>
          <StopError stop={stop} />
          <ActionError error={analyze.error} what="start the analysis" />
          <Note comparison={comparison} />
          {asking && going && (
            <StopDialog
              comparison={comparison}
              running={comparison.results.reduce((sum, each) => sum + each.running, 0)}
              stop={stop}
              onClose={() => {
                setAsking(false);
              }}
            />
          )}
        </>
      }
    />
  );
}

export function ComparisonView({ project, id }: { project: string; id: number }) {
  const comparison = useQuery(comparisonQuery(project, id));
  const data = comparison.data;
  useNarrowFrame({
    back: {
      label: "Comparisons",
      to: "/projects/$project/improve/comparisons",
      params: { project },
    },
  });
  const sidebar = (
    <ImproveNav
      project={project}
      view="comparisons"
      sub={{
        label: data?.experiment ?? "Comparison",
        link: {
          to: "/projects/$project/improve/comparisons/$id",
          params: { project, id: String(id) },
        },
      }}
    />
  );
  return (
    <Page
      sidebar={sidebar}
      {...(data
        ? { header: <Header project={project} comparison={data} /> }
        : { title: "Comparison" })}
    >
      {comparison.isPending && <Loading label="Loading the comparison…" />}
      {comparison.isError && !data && (
        <ErrorState
          message="Could not load the comparison."
          onRetry={() => void comparison.refetch()}
        />
      )}
      {data && (
        <>
          <ComparisonResult comparison={data} />
          <ComparisonReport project={project} comparison={data} />
          <ComparisonByTask project={project} comparison={data} />
          <ComparisonRuns project={project} id={id} tasks={data.task_results} />
        </>
      )}
    </Page>
  );
}
