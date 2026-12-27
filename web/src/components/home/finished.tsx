import { useQueries, useQuery } from "@tanstack/react-query";

import { latestFinishedQuery } from "@/api/finished-queries";
import { projectsQuery } from "@/api/queries";
import { HOME_SHOWN, HomeSection } from "@/components/home/section";
import { Empty, ErrorState, Loading } from "@/components/states";
import { FinishedTable, type Finished } from "@/components/tasks/finished-tasks";
import { apiDate } from "@/lib/format";

// Home's Finished (docs/spec/ui-home.md, Home): the few tasks closed last (`HOME_SHOWN`), of one
// project or every one, in the Tasks page's Finished table. A project's heading opens its Finished view; there is no
// such page across projects.

function closedAt(entry: Finished): number {
  return entry.task.closed_at ? apiDate(entry.task.closed_at).getTime() : 0;
}

/** The tasks closed last in each of `projects`, together, newest first. */
function useLatest(projects: readonly string[]) {
  return useQueries({
    queries: projects.map((project) => latestFinishedQuery(project, HOME_SHOWN)),
    combine: (lists) => ({
      pending: lists.some((list) => list.isPending),
      error: lists.find((list) => list.isError)?.error,
      refetch: () => {
        for (const list of lists) void list.refetch();
      },
      rows: lists
        .flatMap((list, index) =>
          (list.data?.tasks ?? []).map((task) => ({ project: projects[index] ?? "", task })),
        )
        .sort((a, b) => closedAt(b) - closedAt(a))
        .slice(0, HOME_SHOWN),
    }),
  });
}

export function HomeFinished({ project }: { project?: string | undefined }) {
  const projects = useQuery({ ...projectsQuery, enabled: !project });
  const names = project ? [project] : (projects.data ?? []).map((known) => known.name);
  const latest = useLatest(names);
  const link = project
    ? ({
        to: "/projects/$project/tasks",
        params: { project },
        search: { view: "finished" },
      } as const)
    : undefined;
  return (
    <HomeSection id="home-finished" title="Recently finished" count={null} link={link}>
      {(latest.pending || (!project && projects.isPending)) && (
        <Loading label="Loading the finished tasks…" />
      )}
      {latest.error && (
        <ErrorState
          message="Could not load the finished tasks"
          error={latest.error}
          onRetry={latest.refetch}
        />
      )}
      {!latest.pending && !latest.error && latest.rows.length === 0 && (
        <Empty title="No finished tasks yet" sketch="seedling" size="small" />
      )}
      {latest.rows.length > 0 && <FinishedTable rows={latest.rows} across={!project} />}
    </HomeSection>
  );
}
