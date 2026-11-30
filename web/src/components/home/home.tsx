import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectInsightsQuery } from "@/api/insight-queries";
import { Flow } from "@/components/home/flow";
import { NeedsYou } from "@/components/home/needs-you";
import { InsightTiles } from "@/components/insights/project-insights";
import { DayCharts } from "@/components/insights/day-charts";
import { ErrorState, Loading } from "@/components/states";
import { FinishedTasks } from "@/components/tasks/finished-tasks";

// A project's home (docs/spec/11-ui-and-notifications.md, Home) is about that project: Needs you beside its Flow
// (running, next up, held), Finished, then its week. The user home at `/` is `routes/home.tsx`: your projects and your
// inbox across them.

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
