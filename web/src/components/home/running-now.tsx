import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { activeRunsQuery } from "@/api/home-queries";
import { projectsQuery } from "@/api/queries";
import { RUN_COLUMNS } from "@/components/runs/columns";
import { RunRow } from "@/components/runs/run-row";
import { ErrorState, Loading } from "@/components/states";
import { useNow } from "@/lib/use-now";

// Home's "Running now" (docs/spec/11-ui-and-notifications.md, Home): the runs in progress, as the Runs page shows them.

export function RunningNow({ project }: { project?: string | undefined }) {
  const runs = useQuery(activeRunsQuery(project));
  const projects = useQuery({ ...projectsQuery, enabled: !project });
  const names = new Map(projects.data?.map((known) => [known.id, known.name]));
  const now = useNow();
  return (
    <section aria-labelledby="home-running" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="home-running" className="text-lg font-semibold">
          Running now
        </h2>
        {project ? (
          <Link
            to="/$project/runs"
            params={{ project }}
            className="text-sm text-sage-ink hover:underline"
          >
            All runs
          </Link>
        ) : (
          <Link to="/runs" className="text-sm text-sage-ink hover:underline">
            All runs
          </Link>
        )}
      </div>
      {runs.isPending && <Loading label="Loading runs…" />}
      {runs.isError && (
        <ErrorState message="Could not load the runs." onRetry={() => void runs.refetch()} />
      )}
      {runs.data?.length === 0 && <p className="text-muted-foreground">Nothing is running.</p>}
      {runs.data && runs.data.length > 0 && (
        <div className="overflow-x-auto rounded-md border bg-card">
          <table aria-label="Running now" className="w-full min-w-[56rem] text-left">
            <thead className="text-xs text-muted-foreground">
              <tr>
                {RUN_COLUMNS.map((column) => (
                  <th key={column} scope="col" className="px-3 py-2 font-medium">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runs.data.map((run) => (
                <RunRow
                  key={run.id}
                  run={run}
                  now={now}
                  project={project ? undefined : names.get(run.project_id)}
                  projectName={project ?? names.get(run.project_id)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
