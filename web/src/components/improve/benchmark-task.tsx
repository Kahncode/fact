import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { benchmarkPointsQuery, benchmarkTaskQuery } from "@/api/improve-queries";
import { DetailHeader } from "@/components/detail-header";
import { ProgressChip, RunDots } from "@/components/improve/benchmark-cells";
import { BenchmarkResults } from "@/components/improve/benchmark-results";
import { BenchmarkRuns } from "@/components/improve/benchmark-runs";
import { DeleteBenchmark, RunBenchmark } from "@/components/improve/benchmark-task-actions";
import { BenchmarkText } from "@/components/improve/benchmark-text";
import { ImproveNav } from "@/components/improve/improve-nav";
import { ComparisonNote } from "@/components/improve/in-comparison";
import { TaskLink } from "@/components/links";
import { Page } from "@/components/page";
import { ResultsChatButton } from "@/components/results-chat/results-chat-button";
import { RelativeTime } from "@/components/relative-time";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { ContentTabs } from "@/components/ui/content-tabs";
import { runRows } from "@/lib/benchmark-history";
import { useNarrowFrame } from "@/lib/narrow";

// A benchmark task's page (docs/spec/benchmarks.md, The Benchmarks view), `improve/benchmarks/<key>`, laid out as a
// task's: the task it copies over its title, where it stands and how its latest runs went, Run, Chat and Delete, the
// comparison that uses it now, then three
// tabs: Results (a chart per measure and the history of what changed), Runs, and Task (its text and where it starts).

type Task = Schemas["BenchmarkTaskOut"];
type Point = Schemas["PointOut"];
type Tab = "results" | "runs" | "task";

const FIRST_READ = 50; // the history read at first; a task run for months has more
const MOST = 200; // what the API gives at once

function Header({
  project,
  task,
  points,
}: {
  project: string;
  task: Task;
  points: readonly Point[];
}) {
  const latest = points.at(-1);
  return (
    <DetailHeader
      above={
        <span className="inline-flex items-center gap-1 text-sm text-ink-muted">
          {task.copied_from ? (
            <>
              Benchmark of <TaskLink project={project} taskKey={task.copied_from} short />
            </>
          ) : (
            "Benchmark, written by hand"
          )}
        </span>
      }
      title={task.title}
      facts={
        <>
          <ProgressChip progress={task.progress} />
          {latest && latest.runs > 0 && (
            <span className="inline-flex flex-wrap items-center gap-x-2 text-sm text-ink-muted">
              <RunDots project={project} runs={latest.run_list ?? []} />
              <span>
                {latest.succeeded} of {latest.runs} succeeded,{" "}
                <RelativeTime value={latest.created_at} />
              </span>
            </span>
          )}
        </>
      }
      actions={<RunBenchmark project={project} taskKey={task.key} progress={task.progress} />}
      more={
        <>
          <ResultsChatButton
            project={project}
            about={{ subject: "benchmark", name: task.key.split("/").at(-1) ?? "" }}
          />
          <DeleteBenchmark project={project} taskKey={task.key} />
        </>
      }
      below={(task.comparisons ?? []).map((use) => (
        <ComparisonNote key={use.id} project={project} use={use} />
      ))}
    />
  );
}

/** What loads the older history, under it; how far it goes once no more can be read. */
function Earlier({
  limit,
  pending,
  onMore,
}: {
  limit: number;
  pending: boolean;
  onMore: () => void;
}) {
  if (limit >= MOST)
    return <p className="text-xs text-muted-foreground">Older history is not shown.</p>;
  return (
    <Button variant="secondary" size="sm" className="self-start" pending={pending} onClick={onMore}>
      Show earlier
    </Button>
  );
}

function Tabs({ project, task }: { project: string; task: Task }) {
  const [tab, setTab] = useState<Tab>("results");
  const [limit, setLimit] = useState(FIRST_READ);
  const read = useQuery({
    ...benchmarkPointsQuery(project, task.key, limit),
    placeholderData: keepPreviousData,
  });
  const points = read.data ?? [];
  const truncated =
    points.length >= FIRST_READ && (read.isPlaceholderData || points.length >= limit);
  const runs = runRows(points);
  const tabs = [
    { id: "results", label: "Results" },
    { id: "runs", label: read.data && !truncated ? `Runs ${String(runs.length)}` : "Runs" },
    { id: "task", label: "Task" },
  ] as const;
  const earlier = truncated && (
    <Earlier
      limit={limit}
      pending={read.isPlaceholderData}
      onMore={() => {
        setLimit(MOST);
      }}
    />
  );
  return (
    <>
      <ContentTabs
        label="Benchmark task"
        tabs={tabs}
        value={tab}
        onChange={setTab}
        tabId={(id) => `bench-tab-${id}`}
        panelId={(id) => `bench-panel-${id}`}
      />
      <div
        role="tabpanel"
        id={`bench-panel-${tab}`}
        aria-labelledby={`bench-tab-${tab}`}
        className="flex min-w-0 flex-col gap-6"
      >
        {tab === "task" && <BenchmarkText project={project} task={task} />}
        {tab !== "task" && read.isPending && <Loading label="Loading its runs…" />}
        {tab !== "task" && read.isError && (
          <ErrorState
            message="Could not load its runs"
            error={read.error}
            onRetry={() => void read.refetch()}
          />
        )}
        {tab === "results" && read.data && (
          <BenchmarkResults
            project={project}
            progress={task.progress}
            points={points}
            truncated={truncated}
          />
        )}
        {tab === "runs" &&
          read.data &&
          (runs.length > 0 ? (
            <BenchmarkRuns project={project} rows={runs} />
          ) : (
            <Empty title="No runs yet" sketch="clock" size="page">
              It takes a few laps.
            </Empty>
          ))}
        {tab !== "task" && earlier}
      </div>
    </>
  );
}

export function BenchmarkTaskView({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useQuery(benchmarkTaskQuery(project, taskKey));
  const latest = useQuery(benchmarkPointsQuery(project, taskKey, FIRST_READ)).data ?? [];
  useNarrowFrame({
    back: { label: "Benchmarks", to: "/projects/$project/improve/benchmarks", params: { project } },
  });
  const sidebar = (
    <ImproveNav
      project={project}
      view="benchmarks"
      sub={{
        label: task.data?.title ?? "Benchmark task",
        link: {
          to: "/projects/$project/improve/benchmarks/$key",
          params: { project, key: taskKey },
        },
      }}
    />
  );
  return (
    <Page
      sidebar={sidebar}
      {...(task.data
        ? { header: <Header project={project} task={task.data} points={latest} /> }
        : { title: "Benchmark task" })}
    >
      {task.isPending && <Loading label="Loading the benchmark task…" />}
      {task.isError && (
        <ErrorState
          message="Could not load the benchmark task"
          error={task.error}
          onRetry={() => void task.refetch()}
        />
      )}
      {task.data && <Tabs key={taskKey} project={project} task={task.data} />}
    </Page>
  );
}
