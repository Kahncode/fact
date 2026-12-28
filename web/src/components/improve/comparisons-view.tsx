import { useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { comparisonsQuery, loadedRows, useStopComparison } from "@/api/comparison-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import {
  ComparisonChip,
  ComparisonName,
  ResultLine,
  RunsDone,
  SetupTags,
} from "@/components/improve/comparison-parts";
import { ImproveNav } from "@/components/improve/improve-nav";
import { StopButton, StopDialog, StopError } from "@/components/improve/stop-comparison";
import { LoadMore } from "@/components/load-more";
import { Page } from "@/components/page";
import { RelativeTime } from "@/components/relative-time";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { counted, isGoing, NEXT_STEPS, setupNames, type ComparisonRow } from "@/lib/comparisons";
import type { Column } from "@/lib/table";

// Improve's Comparisons view (docs/spec/benchmarks.md, The Comparisons view): every comparison of the project, newest
// first, those that ended included, each with where it stands, how many of its runs ended and its result in one line.
// One that goes has Stop comparison. A row opens the comparison.

export const COMPARISONS_SUBTITLE =
  "The same benchmark tasks in several setups, run dry. A setup is a variant or the default, on a runner pool.";

function NameLink({ project, comparison }: { project: string; comparison: ComparisonRow }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/improve/comparisons/$id"
      params={{ project, id: String(comparison.id) }}
      className="font-medium hover:underline focus-visible:outline-none"
    >
      <ComparisonName experiment={comparison.experiment} />
    </Link>
  );
}

function columns(project: string, onStop: (row: ComparisonRow) => void): Column<ComparisonRow>[] {
  return [
    {
      id: "what",
      header: "Experiment and setups",
      cell: (row) => (
        <div className="flex flex-col items-start gap-1">
          <NameLink project={project} comparison={row} />
          <SetupTags comparison={row} />
        </div>
      ),
      item: "title",
      itemCell: (row) => <NameLink project={project} comparison={row} />,
    },
    {
      id: "state",
      header: "State",
      cell: (row) => <ComparisonChip state={row.state} size="sm" />,
      item: 0,
    },
    {
      id: "runs",
      header: "Runs done",
      align: "right",
      cell: (row) => (
        <span className="flex flex-col items-end">
          <RunsDone comparison={row} />
          <span className="text-xs text-muted-foreground">{counted(row.tasks.length, "task")}</span>
        </span>
      ),
      item: 1,
      itemCell: (row) => (
        <>
          <RunsDone comparison={row} />
          &nbsp;runs
        </>
      ),
    },
    {
      id: "tasks",
      header: "Tasks",
      cell: (row) => counted(row.tasks.length, "task"),
      item: 2,
      itemOnly: true,
    },
    {
      id: "setups",
      header: "Setups",
      cell: (row) => setupNames(row).join(", "),
      item: 3,
      itemOnly: true,
    },
    {
      id: "result",
      header: "Result",
      cell: (row) => <ResultLine comparison={row} />,
      item: 4,
      itemCell: (row) => row.verdict?.next_step && NEXT_STEPS[row.verdict.next_step],
    },
    {
      id: "started",
      header: "Started",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: (row) => <RelativeTime value={row.started_at} />,
      item: 5,
    },
    {
      id: "stop",
      header: "",
      align: "right",
      cell: (row) =>
        isGoing(row) && (
          <StopButton
            size="sm"
            onAsk={() => {
              onStop(row);
            }}
          />
        ),
    },
  ];
}

function List({ project }: { project: string }) {
  const pages = useInfiniteQuery(comparisonsQuery(project));
  const stop = useStopComparison(project);
  const [stopping, setStopping] = useState<ComparisonRow>();
  if (!pages.data) {
    if (pages.isError)
      return (
        <ErrorState
          message="Could not load the comparisons."
          onRetry={() => void pages.refetch()}
        />
      );
    return <Loading label="Loading the comparisons…" />;
  }
  const rows = loadedRows(pages.data);
  if (rows.length === 0)
    return (
      <Empty title="No comparisons yet" sketch="cups" size="page">
        Two cups, one winner.
      </Empty>
    );
  return (
    <>
      <StopError stop={stop} />
      <DataTable
        label="Comparisons"
        columns={columns(project, setStopping)}
        rows={rows}
        rowKey={(row) => String(row.id)}
        linked
        rowKeys="Comparisons"
        minWidth="min-w-[56rem]"
      />
      <LoadMore pages={pages} />
      {stopping && (
        <StopDialog
          comparison={stopping}
          stop={stop}
          onClose={() => {
            setStopping(undefined);
          }}
        />
      )}
    </>
  );
}

export function ComparisonsView({ project }: { project: string }) {
  const navigate = useNavigate();
  return (
    <Page
      title="Comparisons"
      subtitle={COMPARISONS_SUBTITLE}
      sidebar={<ImproveNav project={project} view="comparisons" />}
      actions={
        <Button
          writes
          onClick={() =>
            void navigate({ to: "/projects/$project/improve/new-comparison", params: { project } })
          }
        >
          <Icon name="compare" />
          New comparison
        </Button>
      }
    >
      <List project={project} />
    </Page>
  );
}
