import { useQuery } from "@tanstack/react-query";

import { projectInsightsQuery, workflowInsightsQuery } from "@/api/insight-queries";
import { projectWorkflowsQuery } from "@/api/queries";
import { ProjectInsightsView } from "@/components/insights/project-insights";
import { WorkflowInsightsView } from "@/components/insights/workflow-insights";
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

// A project's Insights tab at `/<project>/insights` (docs/spec/11-ui-and-notifications.md, Insights): the project
// view, or one workflow's (`?workflow=<type>`), over a time range (`?range=7d|30d|90d`, 30 days by default). The
// filters sit in one row above the charts.

function Filters({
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
  const range = search.range ?? DEFAULT_RANGE;
  return (
    <div className="flex flex-wrap items-end gap-4">
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        View
        <select
          className="h-8 rounded-md border bg-card px-2 text-sm text-foreground"
          value={search.workflow ?? ""}
          onChange={(event) => {
            onSearchChange({ ...search, workflow: event.target.value || undefined });
          }}
        >
          <option value="">Whole project</option>
          {names.map((name) => (
            <option key={name} value={name}>
              Workflow {name}
            </option>
          ))}
        </select>
      </label>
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
      <Filters project={project} search={search} onSearchChange={onSearchChange} />
      {search.workflow ? (
        <WorkflowBody project={project} workflow={search.workflow} range={range} />
      ) : (
        <ProjectBody project={project} range={range} />
      )}
    </Page>
  );
}
