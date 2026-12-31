import { useQuery } from "@tanstack/react-query";
import { Navigate } from "@tanstack/react-router";

import { projectInsightsQuery, workflowInsightsQuery } from "@/api/insight-queries";
import { projectWorkflowsQuery } from "@/api/queries";
import { ProjectInsightsView } from "@/components/insights/project-insights";
import { RangeBar } from "@/components/insights/version-bar";
import { RangeSwitch } from "@/components/insights/range-switch";
import { WorkflowInsightsView } from "@/components/insights/workflow-insights";
import type { ReactNode } from "react";
import { Page, PageTitle } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { SideNav } from "@/components/ui/side-nav";
import {
  DEFAULT_RANGE,
  RANGE_LABELS,
  RANGES,
  type InsightsSearch,
  type Range,
} from "@/lib/insights";
import { useSwitched } from "@/lib/switched";
import { useNow } from "@/lib/use-now";

// A project's Insights tab at `/<project>/insights` (docs/spec/ui-insights.md, Insights; Insights
// navigation: Left sidebar): the dashboard picked in the left sidebar, the project overview or one workflow's dashboard
// (`?workflow=<type>`, `?version=<n>` for one of its versions, `?stage=<id>` for a stage's open panel), over a time range (`?range=7d|30d|90d`, 7 days
// by default) switched in the bar pinned to the top of the window (a workflow's version bar, or `RangeBar` on the overview).

const INSIGHTS = "/projects/$project/insights";

/** The sidebar: the project overview, then one item per workflow (a workflow's per-stage numbers). */
function Dashboards({ project, search }: { project: string; search: InsightsSearch }) {
  const workflows = useQuery(projectWorkflowsQuery(project));
  const names = (workflows.data?.workflows ?? []).map((workflow) => workflow.name);
  // a workflow named in the URL keeps its item while the list loads, and once it is no longer defined
  if (search.workflow && !names.includes(search.workflow)) names.push(search.workflow);
  return (
    <SideNav
      label="Insights"
      groups={[
        {
          items: [
            {
              label: "Overview",
              icon: "insights",
              current: search.workflow === undefined,
              link: { to: INSIGHTS, params: { project }, search: { range: search.range } },
            },
          ],
        },
        {
          title: "Workflows",
          items: names.map((name) => ({
            label: name,
            icon: "workflow",
            current: name === search.workflow,
            link: {
              to: INSIGHTS,
              params: { project },
              search: { range: search.range, workflow: name },
            },
          })),
        },
      ]}
    />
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
  if (insights.isPending) return <Loading label="Loading the insights…" size="page" />;
  if (insights.isError) {
    return (
      <ErrorState
        message="Could not load the insights"
        error={insights.error}
        onRetry={() => void insights.refetch()}
      />
    );
  }
  // no run in the range: every chart would be at nothing, so the empty state takes their place
  if (insights.data.runs === 0) {
    return (
      <Empty title="No runs in this range" sketch="boat" size="page">
        A quiet stretch.
      </Empty>
    );
  }
  return <ProjectInsightsView insights={insights.data} scope={{ project, range }} />;
}

function WorkflowBody({
  project,
  workflow,
  range,
  version,
  stage,
  sidebar,
  ranges,
  onVersion,
  onStage,
}: {
  project: string;
  workflow: string;
  range: Range;
  version: number | undefined;
  /** The stage whose panel is open. */
  stage: string | undefined;
  sidebar: ReactNode;
  /** The range switch, in the pinned bar. */
  ranges: ReactNode;
  onVersion: (version: number | undefined) => void;
  onStage: (stage: string | undefined) => void;
}) {
  const now = useNow(60_000); // the graph draws no running step: no need to tick every second
  const insights = useQuery(workflowInsightsQuery(project, workflow, range, version));
  const subtitle = (
    <>
      Workflow <span className="font-mono font-bold">{workflow}</span>
    </>
  );
  if (insights.isPending || insights.isError) {
    return (
      <Page title="Insights" subtitle={subtitle} sidebar={sidebar}>
        <RangeBar ranges={ranges} />
        {insights.isPending ? (
          <Loading label="Loading the insights…" size="page" />
        ) : (
          <ErrorState
            message={`Could not load the insights of ${workflow}`}
            error={insights.error}
            onRetry={() => void insights.refetch()}
          />
        )}
      </Page>
    );
  }
  return (
    <WorkflowInsightsView
      insights={insights.data}
      stale={insights.isPlaceholderData}
      now={now}
      range={range}
      sidebar={sidebar}
      ranges={ranges}
      stage={stage}
      onStage={onStage}
      header={<PageTitle title="Insights" subtitle={subtitle} />}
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

/** Whether a switch of project carried over a workflow this project turns out not to have. */
function useLacksWorkflow(project: string, workflow: string | undefined): boolean {
  const switched = useSwitched(project);
  // the sidebar's own read
  const { data, isSuccess } = useQuery({
    ...projectWorkflowsQuery(project),
    enabled: switched && workflow !== undefined,
  });
  if (!switched || workflow === undefined || !isSuccess) return false;
  return !data.workflows.some((known) => known.name === workflow);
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
  const ranges = <Ranges search={search} onSearchChange={onSearchChange} />;
  const sidebar = <Dashboards project={project} search={search} />;
  if (useLacksWorkflow(project, search.workflow)) {
    return <Navigate to={INSIGHTS} params={{ project }} search={{ range: search.range }} replace />;
  }
  if (search.workflow) {
    // a workflow's dashboard opens a stage in the split view, so it lays the page out itself
    return (
      <WorkflowBody
        project={project}
        workflow={search.workflow}
        range={range}
        version={search.version}
        stage={search.stage}
        sidebar={sidebar}
        ranges={ranges}
        onVersion={(version) => {
          onSearchChange({ ...search, version });
        }}
        onStage={(stage) => {
          onSearchChange({ ...search, stage });
        }}
      />
    );
  }
  return (
    <Page title="Insights" subtitle="Overview" sidebar={sidebar}>
      <RangeBar ranges={ranges} />
      <ProjectBody project={project} range={range} />
    </Page>
  );
}
