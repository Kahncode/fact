import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { weekInsightsQuery } from "@/api/home-queries";
import { projectInsightsQuery } from "@/api/insight-queries";
import { projectsQuery } from "@/api/queries";
import { HeldBanners } from "@/components/home/banners";
import { InboxWidget } from "@/components/home/inbox-widget";
import { RunningNow } from "@/components/home/running-now";
import { UpNext } from "@/components/home/up-next";
import { InsightTiles } from "@/components/insights/project-insights";
import { DayCharts } from "@/components/insights/day-charts";
import { ErrorState, Loading } from "@/components/states";

// Home (docs/spec/11-ui-and-notifications.md, Home): what needs you and how the factory is doing, for one project or,
// without `project`, across projects. In order: the banners of what holds new runs, the inbox, the numbers of the
// last 7 days, the PRs merged and the runs per day; lower, what is running and what is up next.

function Week({ insights }: { insights: UseQueryResult<Schemas["Insights"]> }) {
  if (insights.isPending) return <Loading label="Loading the numbers…" />;
  if (insights.isError) {
    return (
      <ErrorState message="Could not load the numbers." onRetry={() => void insights.refetch()} />
    );
  }
  return (
    <div className="flex flex-col gap-6 xl:col-span-2">
      <section aria-labelledby="home-week" className="flex flex-col gap-3">
        <h2 id="home-week" className="text-lg font-semibold">
          Last 7 days
        </h2>
        <InsightTiles insights={insights.data} />
      </section>
      <DayCharts days={insights.data.days} merged={insights.data.merged_days} />
    </div>
  );
}

function ProjectWeek({ project }: { project: string }) {
  return <Week insights={useQuery(projectInsightsQuery(project, "7d"))} />;
}

function AllWeek() {
  return <Week insights={useQuery(weekInsightsQuery)} />;
}

export function HomeView({ project }: { project?: string | undefined }) {
  const projects = useQuery(projectsQuery);
  const shown = (projects.data ?? []).filter((known) => !project || known.name === project);
  return (
    // Widgets side by side on a wide screen: what needs you and what comes next, then the week, then what runs.
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <div className="xl:col-span-2">
        <HeldBanners projects={shown} paused={!project} />
      </div>
      <InboxWidget project={project} />
      <UpNext project={project} />
      {project ? <ProjectWeek project={project} /> : <AllWeek />}
      <div className="min-w-0 xl:col-span-2">
        <RunningNow project={project} />
      </div>
    </div>
  );
}
