import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { weekInsightsQuery } from "@/api/home-queries";
import { projectInsightsQuery } from "@/api/insight-queries";
import { projectsQuery } from "@/api/queries";
import { HeldBanners } from "@/components/home/banners";
import { Flow } from "@/components/home/flow";
import { InFlightList } from "@/components/home/in-flight";
import { NeedsYou } from "@/components/home/needs-you";
import { ProjectsStrip } from "@/components/home/projects-strip";
import { InsightTiles } from "@/components/insights/project-insights";
import { DayCharts } from "@/components/insights/day-charts";
import { ErrorState, Loading } from "@/components/states";
import { FinishedTasks } from "@/components/tasks/finished-tasks";

// Home (docs/spec/11-ui-and-notifications.md, Home), two pages. The user home at `/` is about you across projects: the
// paused projects' banners, the projects with what needs you in each, then Needs you, In flight and Finished, each one
// list with project chips, then every project's numbers of the last 7 days. A project's home is about that project:
// Needs you beside its Flow (running, next up, held), Finished, then its week.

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

/** The user home, across projects. */
export function UserHomeView() {
  const projects = useQuery(projectsQuery);
  return (
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <div className="flex flex-col gap-3 xl:col-span-2">
        <HeldBanners projects={projects.data ?? []} />
        <ProjectsStrip />
      </div>
      <NeedsYou />
      <InFlightList title="In flight" top />
      <div className="min-w-0 xl:col-span-2">
        <FinishedTasks />
      </div>
      <AllWeek />
    </div>
  );
}

/** A project's home. Its paused banner tops every page of the project (`ProjectLayout`), so it is not repeated here. */
export function ProjectHomeView({ project }: { project: string }) {
  return (
    <div className="grid items-start gap-6 xl:grid-cols-2">
      <NeedsYou project={project} />
      <Flow project={project} />
      <div className="min-w-0 xl:col-span-2">
        <FinishedTasks project={project} />
      </div>
      <ProjectWeek project={project} />
    </div>
  );
}
