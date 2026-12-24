import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { experimentsQuery } from "@/api/improve-queries";
import { DataTable } from "@/components/data-table";
import { ArmTags, MeasureChange, Recommendation } from "@/components/improve/experiment-parts";
import { ImproveNav } from "@/components/improve/improve-nav";
import { Page } from "@/components/page";
import { RelativeTime } from "@/components/relative-time";
import { EditButton } from "@/components/settings/edit-button";
import { Empty, LiveQuery } from "@/components/states";
import { NEW_EXPERIMENT_PROMPT } from "@/lib/improve";
import type { Column } from "@/lib/table";

// Improve's Experiments view (docs/spec/experiments.md, Experiments): the project's experiments,
// active (declared in `.fact/project.yaml`) then ended (only in their runs), each with its arms, its exposed runs per
// arm, how the variant's median cost and machine time compare with the default's, and its latest report. New
// experiment opens AI edit with the experiment's prompt. A row opens the experiment.

type Experiment = Schemas["ExperimentOut"];

const ACTIVE = "Active";
const ENDED = "Ended";

function columns(project: string): Column<Experiment>[] {
  return [
    {
      id: "name",
      header: "Experiment",
      cell: (experiment) => (
        <div className="flex flex-col gap-0.5">
          <Link
            data-row-link
            to="/projects/$project/improve/experiments/$name"
            params={{ project, name: experiment.name }}
            className="font-mono font-medium hover:underline"
          >
            {experiment.name}
          </Link>
          {experiment.description && (
            <span className="line-clamp-2 max-w-prose text-xs text-muted-foreground">
              {experiment.description}
            </span>
          )}
        </div>
      ),
    },
    { id: "arms", header: "Arms", cell: (experiment) => <ArmTags experiment={experiment} /> },
    {
      id: "exposed",
      header: "Exposed runs",
      hint: "The runs that reached the experiment's branch and ended, per arm: only these count.",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (experiment) => experiment.arms.map((arm) => arm.runs).join(" · ") || "0",
    },
    {
      id: "cost",
      header: "Cost (median)",
      hint: "The variant's median cost per run against the default arm's.",
      align: "right",
      className: "font-mono",
      cell: (experiment) => <MeasureChange experiment={experiment} measure="cost_usd" />,
    },
    {
      id: "time",
      header: "Machine time",
      align: "right",
      className: "font-mono",
      cell: (experiment) => <MeasureChange experiment={experiment} measure="machine_seconds" />,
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
          message={NEW_EXPERIMENT_PROMPT}
          variant="default"
        />
      }
    >
      <LiveQuery
        query={experiments}
        source="the experiments"
        loading="Loading the experiments…"
        failed="Could not load the experiments."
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
