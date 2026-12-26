import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectInsightsQuery } from "@/api/insight-queries";
import { HomeFinished } from "@/components/home/finished";
import { NeedsYou } from "@/components/home/needs-you";
import { Queue } from "@/components/home/queue";
import { HomeSection } from "@/components/home/section";
import { InsightTiles } from "@/components/insights/project-insights";
import { DayCharts } from "@/components/insights/day-charts";
import { TrendCharts } from "@/components/insights/trend-charts";
import { ErrorState, Loading } from "@/components/states";

// A project's home (docs/spec/ui-home.md, Home) is about that project: its Inbox beside its Queue
// (running, next up, held), its week (with cost and human actions per day), then Finished. Each list shows its first few
// rows, its heading opening the page that has them all. The user home at `/` is `user-home.tsx`: what
// needs you across your projects, then the projects.

/**
 * The week's numbers and per-day charts. A project's week (`project`) heads with a link to its Insights tab over the
 * same 7 days and adds cost and human actions per day; across projects there is no Insights page to open.
 */
function Week({
  insights,
  project,
}: {
  insights: UseQueryResult<Schemas["ProjectInsights"]>;
  project?: string;
}) {
  if (insights.isPending) return <Loading label="Loading the last 7 days…" size="page" />;
  if (insights.isError) {
    return (
      <ErrorState
        message="Could not load the last 7 days"
        error={insights.error}
        onRetry={() => void insights.refetch()}
      />
    );
  }
  const link = project
    ? ({ to: "/projects/$project/insights", params: { project }, search: { range: "7d" } } as const)
    : undefined;
  return (
    <div className="flex flex-col gap-6 xl:col-span-2">
      <HomeSection id="home-week" title="Last 7 days" count={null} link={link}>
        <InsightTiles insights={insights.data} />
      </HomeSection>
      <DayCharts days={insights.data.days} merged={insights.data.merged_days} />
      {project && <TrendCharts insights={insights.data} />}
    </div>
  );
}

function ProjectWeek({ project }: { project: string }) {
  return <Week insights={useQuery(projectInsightsQuery(project, "7d"))} project={project} />;
}

/**
 * A project's home. Its paused banner tops every page of the project (`ProjectLayout`), so it is not repeated here. Its
 * Inbox is every reader's: its rows carry no action.
 */
export function ProjectHomeView({ project }: { project: string }) {
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <NeedsYou project={project} />
      <Queue project={project} />
      <ProjectWeek project={project} />
      <div className="min-w-0 xl:col-span-2">
        <HomeFinished project={project} />
      </div>
    </div>
  );
}
