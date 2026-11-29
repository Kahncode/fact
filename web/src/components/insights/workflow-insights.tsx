import type { Schemas } from "@/api/client";
import { StagesTable, WhereRunsFail } from "@/components/insights/stages";
import { DataTable } from "@/components/data-table";
import { RunGraph } from "@/components/run/run-graph";
import { formatShare, stageLines } from "@/lib/insights";
import type { Column } from "@/lib/table";

type WorkflowInsights = Schemas["WorkflowInsights"];
type Stage = Schemas["ManifestStage"];

// A workflow's dashboard (docs/spec/11-ui-and-notifications.md, Pages, refined: Workflows): the workflow's stage graph
// with cost, time, attempts and failure rate on each stage, the same numbers as a table, where its runs fail, and the
// builds that ran it.

/** The latest manifest, else the stages the window's runs ran, in the API's order. */
function manifestOf(insights: WorkflowInsights): Stage[] {
  if (insights.manifest) return insights.manifest;
  return insights.stages.map((stage) => ({
    id: stage.stage_id,
    label: stage.label,
    kind: "agent",
  }));
}

type Build = WorkflowInsights["builds"][number];

const BUILD_COLUMNS: Column<Build>[] = [
  {
    id: "build",
    header: "Build",
    cell: (build) =>
      build.worker_version ? <code>{build.worker_version}</code> : <span>Not recorded</span>,
    sort: (build) => build.worker_version,
  },
  {
    id: "runs",
    header: "Runs",
    cell: (build) => build.runs,
    sort: (build) => build.runs,
    align: "right",
    className: "font-mono",
  },
  {
    id: "finished",
    header: "Finished",
    cell: (build) => build.finished,
    sort: (build) => build.finished,
    align: "right",
    className: "font-mono",
  },
  {
    id: "success",
    header: "Success rate",
    cell: (build) => formatShare(build.success_rate),
    sort: (build) => build.success_rate,
    align: "right",
    className: "font-mono",
  },
];

function BuildsTable({ builds }: { builds: WorkflowInsights["builds"] }) {
  if (builds.length === 0) {
    return <p className="text-sm text-muted-foreground">No build ran it in this range.</p>;
  }
  return (
    <DataTable
      label="Builds"
      columns={BUILD_COLUMNS}
      rows={builds}
      rowKey={(build) => build.worker_version ?? ""}
    />
  );
}

export function WorkflowInsightsView({ insights, now }: { insights: WorkflowInsights; now: Date }) {
  const annotations = Object.fromEntries(
    insights.stages.map((stage) => [stage.stage_id, stageLines(stage)]),
  );
  return (
    <>
      <p className="text-sm text-muted-foreground">
        <span className="font-mono font-bold text-foreground">{insights.runs}</span>{" "}
        {insights.runs === 1 ? "run" : "runs"} of {insights.workflow_type} in this range
      </p>
      <RunGraph manifest={manifestOf(insights)} now={now} annotations={annotations} />
      <section aria-labelledby="workflow-stages" className="flex flex-col gap-2">
        <h2 id="workflow-stages" className="text-lg font-semibold">
          Per stage
        </h2>
        <StagesTable stages={insights.stages} />
      </section>
      <WhereRunsFail stages={insights.stages} />
      <section aria-labelledby="workflow-builds" className="flex flex-col gap-2">
        <h2 id="workflow-builds" className="text-lg font-semibold">
          Builds
        </h2>
        <BuildsTable builds={insights.builds} />
      </section>
    </>
  );
}
