import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { experimentsQuery } from "@/api/improve-queries";
import { DataTable } from "@/components/data-table";
import { ArmTags, MeasureChanges, Recommendation } from "@/components/improve/experiment-parts";
import { NEW_EXPERIMENT } from "@/components/agent-prompt/default-messages";
import { ImproveNav } from "@/components/improve/improve-nav";
import { Page } from "@/components/page";
import { RelativeTime } from "@/components/relative-time";
import { EditButton } from "@/components/settings/edit-button";
import { Empty, LiveQuery } from "@/components/states";
import { formatDuration, formatUsd } from "@/lib/format";
import { NEW_EXPERIMENT_PROMPT } from "@/lib/improve";
import type { Column } from "@/lib/table";

// Improve's Experiments view (docs/spec/experiments.md, Experiments): the project's experiments,
// active (declared in `.fact/project.yaml`) then ended (only in their runs), each with its arms, its exposed runs per
// arm, how each variant's median cost and machine time compare with the default's, and its latest report. New
// experiment opens AI edit with the experiment's prompt. A row opens the experiment.

type Experiment = Schemas["ExperimentOut"];

const ACTIVE = "Active";
const ENDED = "Ended";

function NameLink({ project, name }: { project: string; name: string }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/improve/experiments/$name"
      params={{ project, name }}
      className="font-mono font-medium hover:underline focus-visible:outline-none"
    >
      {name}
    </Link>
  );
}

function columns(project: string): Column<Experiment>[] {
  return [
    {
      id: "name",
      header: "Experiment",
      cell: (experiment) => (
        <div className="flex flex-col gap-0.5">
          <NameLink project={project} name={experiment.name} />
          {experiment.description && (
            <span className="line-clamp-2 max-w-prose text-xs text-muted-foreground">
              {experiment.description}
            </span>
          )}
        </div>
      ),
      item: "title",
      itemCell: (experiment) => <NameLink project={project} name={experiment.name} />,
    },
    { id: "arms", header: "Arms", cell: (experiment) => <ArmTags experiment={experiment} /> },
    {
      id: "exposed",
      header: "Exposed runs",
      hint: "The runs that reached the experiment's branch and ended, per arm: only these count.",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (experiment) => experiment.arms.map((arm) => arm.runs).join(" · ") || "0",
      item: 1,
      itemCell: (experiment) => {
        const runs = experiment.arms.reduce((sum, arm) => sum + arm.runs, 0);
        return `${String(runs)} exposed ${runs === 1 ? "run" : "runs"}`;
      },
    },
    {
      id: "cost",
      header: "Cost",
      hint: "Each variant's median cost per run against the default arm's, once the runs tell them apart.",
      align: "right",
      className: "font-mono",
      cell: (experiment) => (
        <MeasureChanges experiment={experiment} measure="cost_usd" format={formatUsd} />
      ),
    },
    {
      id: "time",
      header: "Machine time",
      align: "right",
      className: "font-mono",
      cell: (experiment) => (
        <MeasureChanges experiment={experiment} measure="machine_seconds" format={formatDuration} />
      ),
    },
    {
      id: "report",
      header: "Latest report",
      cell: (experiment) =>
        experiment.latest_report ? (
          <Recommendation report={experiment.latest_report} />
        ) : (
          <span className="text-muted-foreground">Not analysed yet</span>
        ),
      item: 0,
    },
    {
      id: "analysed",
      header: "Analysed",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: (experiment) =>
        experiment.latest_report ? (
          <RelativeTime value={experiment.latest_report.recorded_at} />
        ) : (
          "—"
        ),
      item: 2,
      itemCell: (experiment) =>
        experiment.latest_report && <RelativeTime value={experiment.latest_report.recorded_at} />,
    },
  ];
}

export function ExperimentsView({ project }: { project: string }) {
  const experiments = useQuery(experimentsQuery(project));
  return (
    <Page
      title="Experiments"
      subtitle="Changes tried on a share of live runs, beside the runs that kept the default."
      sidebar={<ImproveNav project={project} view="experiments" />}
      actions={
        <EditButton
          project={project}
          label="New experiment"
          message={NEW_EXPERIMENT}
          about={{ message: NEW_EXPERIMENT_PROMPT }}
          variant="default"
        />
      }
    >
      <LiveQuery
        query={experiments}
        source="the experiments"
        loading="Loading the experiments…"
        failed="Could not load the experiments"
        quiet
      >
        {(data) =>
          data.length === 0 ? (
            <Empty title="No experiments yet" sketch="seedling" size="page">
              Got a hunch?
            </Empty>
          ) : (
            <DataTable
              label="Experiments"
              columns={columns(project)}
              rows={data}
              rowKey={(experiment) => experiment.name}
              linked
              rowKeys="Experiments"
              group={(experiment) => (experiment.declared ? ACTIVE : ENDED)}
              groups={[ACTIVE, ENDED]}
              minWidth="min-w-[56rem]"
            />
          )
        }
      </LiveQuery>
    </Page>
  );
}
