import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { weekInsightsQuery } from "@/api/home-queries";
import { projectInsightsQuery } from "@/api/insight-queries";
import { projectsQuery } from "@/api/queries";
import { HeldBanners } from "@/components/home/banners";
import { HomeFinished } from "@/components/home/finished";
import { NeedsYou } from "@/components/home/needs-you";
import { ProjectsStrip } from "@/components/home/projects-strip";
import { Queue } from "@/components/home/queue";
import { Running } from "@/components/home/running";
import { HomeSection } from "@/components/home/section";
import { InsightTiles } from "@/components/insights/project-insights";
import { DayCharts } from "@/components/insights/day-charts";
import { TrendCharts } from "@/components/insights/trend-charts";
import { ErrorState, Loading } from "@/components/states";

// Home (docs/spec/11-ui-and-notifications.md, Home), two pages. The user home at `/` is about you across projects: the
// paused projects' banners, the projects with what needs you in each, then Needs you beside Running, each one list
// with project chips, then every project's numbers of the last 7 days, then Recently finished. A project's home is about that
// project: Needs you beside its Queue (running, next up, held), its week (with cost and human actions per day), then Finished. Each list shows its first few
// rows, its heading opening the page that has them all.

/**
 * The week's numbers and per-day charts. A project's week (`project`) heads with a link to its Insights tab over the
 * same 7 days and adds cost and human actions per day; across projects there is no Insights page to open.
 */
function Week({
  insights,
  project,
}: {
  insights: UseQueryResult<Schemas["Insights"]>;
  project?: string;
}) {
  if (insights.isPending) return <Loading label="Loading the numbers…" />;
  if (insights.isError) {
    return (
      <ErrorState message="Could not load the numbers." onRetry={() => void insights.refetch()} />
    );
  }
  const link = project
    ? ({ to: "/$project/insights", params: { project }, search: { range: "7d" } } as const)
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

function AllWeek() {
  return <Week insights={useQuery(weekInsightsQuery)} />;
}

/** The user home, across projects. */
export function UserHomeView() {
  const projects = useQuery(projectsQuery);
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <div className="flex flex-col gap-3 xl:col-span-2">
        <HeldBanners projects={projects.data ?? []} />
        <ProjectsStrip />
      </div>
      <NeedsYou />
      <Running />
      <AllWeek />
      <div className="min-w-0 xl:col-span-2">
        <HomeFinished />
      </div>
    </div>
  );
}

/** A project's home. Its paused banner tops every page of the project (`ProjectLayout`), so it is not repeated here. */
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
