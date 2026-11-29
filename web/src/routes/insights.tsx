import { useQuery } from "@tanstack/react-query";

import { projectInsightsQuery, workflowInsightsQuery } from "@/api/insight-queries";
import { projectWorkflowsQuery } from "@/api/queries";
import { ProjectInsightsView } from "@/components/insights/project-insights";
import { WorkflowInsightsView } from "@/components/insights/workflow-insights";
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
// picker, the project overview or one workflow's dashboard (`?workflow=<type>`: its per-stage numbers), over a time
// range (`?range=7d|30d|90d`, 30 days by default), in one row above the charts.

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
              onSearchChange({ ...search, workflow: choice.workflow });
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
  const range = search.range ?? DEFAULT_RANGE;
  return (
    <div role="group" aria-label="Time range" className="flex gap-1">
      {RANGES.map((option: Range) => (
        <Button
          key={option}
          variant={option === range ? "secondary" : "outline"}
          size="sm"
          aria-pressed={option === range}
          onClick={() => {
            onSearchChange({ ...search, range: option === DEFAULT_RANGE ? undefined : option });
          }}
        >
          {RANGE_LABELS[option]}
        </Button>
      ))}
    </div>
  );
}

function ProjectBody({ project, range }: { project: string; range: Range }) {
  const insights = useQuery(projectInsightsQuery(project, range));
  if (insights.isPending) return <Loading label="Loading insights…" />;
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
}: {
  project: string;
  workflow: string;
  range: Range;
}) {
  const now = useNow(60_000); // the graph draws no running step: no need to tick every second
  const insights = useQuery(workflowInsightsQuery(project, workflow, range));
  if (insights.isPending) return <Loading label="Loading insights…" />;
  if (insights.isError) {
    return (
      <ErrorState
        message={`Could not load the insights of ${workflow}.`}
        onRetry={() => void insights.refetch()}
      />
    );
  }
  return <WorkflowInsightsView insights={insights.data} now={now} />;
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
  return (
    <Page title="Insights">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3">
        <Dashboards project={project} search={search} onSearchChange={onSearchChange} />
        <Ranges search={search} onSearchChange={onSearchChange} />
      </div>
      {search.workflow ? (
        <WorkflowBody project={project} workflow={search.workflow} range={range} />
      ) : (
        <ProjectBody project={project} range={range} />
      )}
    </Page>
  );
}
