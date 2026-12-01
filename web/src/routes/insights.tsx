import { useQuery } from "@tanstack/react-query";

import { projectInsightsQuery, workflowInsightsQuery } from "@/api/insight-queries";
import { projectWorkflowsQuery } from "@/api/queries";
import { ProjectInsightsView } from "@/components/insights/project-insights";
import { RangeSwitch } from "@/components/insights/range-switch";
import { WorkflowInsightsView } from "@/components/insights/workflow-insights";
import type { ReactNode } from "react";
import { Icon } from "@/components/icons";
import { Page } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  DEFAULT_RANGE,
  RANGE_LABELS,
  RANGES,
  type InsightsSearch,
  type Range,
} from "@/lib/insights";
import { useNow } from "@/lib/use-now";

// A project's Insights tab at `/<project>/insights` (docs/spec/11-ui-and-notifications.md, Insights): a dashboard
// picker, the project overview or one workflow's dashboard (`?workflow=<type>`, and `?version=<n>` for one of its
// versions), over a time range (`?range=7d|30d|90d`, 30 days by default), in one row above the charts.

/** The dashboard picker: the project overview, or one workflow's dashboard (a workflow's per-stage numbers). */
function Dashboards({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: InsightsSearch;
  onSearchChange: (search: InsightsSearch) => void;
}) {
  const workflows = useQuery(projectWorkflowsQuery(project));
  const names = (workflows.data?.workflows ?? []).map((workflow) => workflow.name);
  if (search.workflow && !names.includes(search.workflow)) names.push(search.workflow);
  const choices: { label: string; workflow: string | undefined }[] = [
    { label: "Project overview", workflow: undefined },
    ...names.map((name) => ({ label: name, workflow: name })),
  ];
  return (
    <div role="group" aria-label="Dashboard" className="flex flex-wrap gap-1">
      {choices.map((choice) => {
        const active = choice.workflow === search.workflow;
        return (
          <Button
            key={choice.label}
            variant={active ? "secondary" : "ghost"}
            size="sm"
            aria-pressed={active}
            aria-label={choice.workflow ? `Workflow ${choice.workflow}` : choice.label}
            onClick={() => {
              onSearchChange({ ...search, workflow: choice.workflow, version: undefined });
            }}
          >
            {choice.workflow ? (
              <>
                <Icon name="workflow" />
                Workflow <span aria-hidden="true">▸</span> {choice.label}
              </>
            ) : (
              <>
                <Icon name="insights" />
                {choice.label}
              </>
            )}
          </Button>
        );
      })}
    </div>
  );
}

function Ranges({
  search,
  onSearchChange,
}: {
  search: InsightsSearch;
  onSearchChange: (search: InsightsSearch) => void;
}) {
  return (
    <RangeSwitch
      options={RANGES}
      labels={RANGE_LABELS}
      value={search.range ?? DEFAULT_RANGE}
      onChange={(option: Range) => {
        onSearchChange({ ...search, range: option === DEFAULT_RANGE ? undefined : option });
      }}
    />
  );
}

function ProjectBody({ project, range }: { project: string; range: Range }) {
  const insights = useQuery(projectInsightsQuery(project, range));
  if (insights.isPending) return <Loading label="Loading the insights…" />;
  if (insights.isError) {
    return (
      <ErrorState message="Could not load the insights." onRetry={() => void insights.refetch()} />
    );
  }
  return <ProjectInsightsView insights={insights.data} />;
}

function WorkflowBody({
  project,
  workflow,
  range,
  version,
  header,
  onVersion,
}: {
  project: string;
  workflow: string;
  range: Range;
  version: number | undefined;
  header: ReactNode;
  onVersion: (version: number | undefined) => void;
}) {
  const now = useNow(60_000); // the graph draws no running step: no need to tick every second
  const insights = useQuery(workflowInsightsQuery(project, workflow, range, version));
  if (insights.isPending || insights.isError) {
    return (
      <Page title="Insights">
        {header}
        {insights.isPending ? (
          <Loading label="Loading the insights…" />
        ) : (
          <ErrorState
            message={`Could not load the insights of ${workflow}.`}
            onRetry={() => void insights.refetch()}
          />
        )}
      </Page>
    );
  }
  return (
    <WorkflowInsightsView
      insights={insights.data}
      now={now}
      range={range}
      header={
        <>
          <h1 className="text-3xl font-semibold">Insights</h1>
          {header}
        </>
      }
      pick={{
        version,
        onVersion: (picked, scroll) => {
          onVersion(picked);
          if (scroll) window.scrollTo({ top: 0, behavior: "smooth" });
        },
      }}
    />
  );
}

export function InsightsPage({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: InsightsSearch;
  onSearchChange: (search: InsightsSearch) => void;
}) {
  const range = search.range ?? DEFAULT_RANGE;
  const toolbar = (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3">
      <Dashboards project={project} search={search} onSearchChange={onSearchChange} />
      <Ranges search={search} onSearchChange={onSearchChange} />
    </div>
  );
  if (search.workflow) {
    // a workflow's dashboard opens a stage in the split view, so it lays the page out itself
    return (
      <WorkflowBody
        project={project}
        workflow={search.workflow}
        range={range}
        version={search.version}
        header={toolbar}
        onVersion={(version) => {
          onSearchChange({ ...search, version });
        }}
      />
    );
  }
  return (
    <Page title="Insights">
      {toolbar}
      <ProjectBody project={project} range={range} />
    </Page>
  );
}
