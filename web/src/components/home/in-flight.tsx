import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { activeRunsQuery } from "@/api/home-queries";
import { projectsQuery } from "@/api/queries";
import { followRowLink } from "@/components/data-table";
import { inFlight, useOpenNotifications, type InFlight } from "@/components/home/home-data";
import { TaskLink } from "@/components/links";
import { ErrorState, Loading } from "@/components/states";
import { ROW } from "@/lib/finished";
import { apiDate, formatDuration } from "@/lib/format";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";

// Home's In flight (docs/spec/11-ui-and-notifications.md, Home): the tasks with a run going, one row per task with what
// its run does now and for how long it has gone; a row opens the task's page. Across projects, the tasks waiting on
// you are under Needs you and not repeated here; a project's Flow lists every one.

function Row({
  entry,
  project,
  across,
  now,
}: {
  entry: InFlight;
  project: string | undefined;
  across: boolean;
  now: Date;
}) {
  const { run } = entry;
  const since = apiDate(run.started_at ?? run.created_at);
  const seconds = Math.max(0, Math.round((now.getTime() - since.getTime()) / 1000));
  return (
    <li onClick={followRowLink} className={ROW}>
      <span className="min-w-0 flex-1 truncate">{run.task_title ?? run.task_key}</span>
      <TaskLink project={project} taskKey={run.task_key} url={run.task_url} short row />
      {across && <span className="text-xs text-muted-foreground">{project}</span>}
      <span
        className={cn(
          "text-xs",
          entry.needsYou || entry.doing.startsWith("Paused")
            ? "text-status-waiting"
            : "text-status-running",
        )}
      >
        {entry.doing}
      </span>
      <span className="font-mono text-xs whitespace-nowrap text-muted-foreground">
        {formatDuration(seconds)}
      </span>
    </li>
  );
}

/** Every run of `project`, or of every project without it. */
function AllRunsLink({ project }: { project: string | undefined }) {
  const style = "text-sm text-sage-ink hover:underline";
  return project ? (
    <Link to="/$project/runs" params={{ project }} className={style}>
      All runs
    </Link>
  ) : (
    <Link to="/runs" className={style}>
      All runs
    </Link>
  );
}

/**
 * The tasks in flight of `project` or, without it, of every project (each row then names its project, and the tasks
 * waiting on you are left to Needs you). `title` names the list: "In flight" on Home, "Running" in a project's Flow.
 */
export function InFlightList({
  project,
  title,
  top = false,
}: {
  project?: string | undefined;
  title: string;
  /** A section of the page itself (Home's In flight), not of a group (a project's Flow). */
  top?: boolean;
}) {
  const runs = useQuery(activeRunsQuery(project));
  const open = useOpenNotifications(project);
  const projects = useQuery({ ...projectsQuery, enabled: !project });
  const names = new Map(projects.data?.map((known) => [known.id, known.name]));
  const now = useNow(30_000);
  const rows = inFlight(runs.data ?? [], open.data ?? []).filter(
    (entry) => project !== undefined || !entry.needsYou,
  );
  const id = `home-${title.toLowerCase().replace(/\W+/g, "-")}`;
  const Heading = top ? "h2" : "h3";
  return (
    <section aria-labelledby={id} className={cn("flex flex-col", top ? "gap-3" : "gap-2")}>
      <div className="flex items-baseline justify-between gap-2">
        <Heading id={id} className={cn("font-semibold", top ? "text-lg" : "text-base")}>
          {title}{" "}
          <span className={cn("font-mono font-bold", top ? "text-base" : "text-sm")}>
            {runs.data ? rows.length : "–"}
          </span>
        </Heading>
        <AllRunsLink project={project} />
      </div>
      {runs.isPending && <Loading label="Loading what runs…" />}
      {runs.isError && (
        <ErrorState message="Could not load the runs." onRetry={() => void runs.refetch()} />
      )}
      {runs.data && rows.length === 0 && (
        <p className="text-sm text-muted-foreground">Nothing is running.</p>
      )}
      {rows.length > 0 && (
        <ul aria-label={title} className="flex flex-col rounded-md border bg-card py-1">
          {rows.map((entry) => {
            const owner = project ?? names.get(entry.run.project_id);
            return (
              <Row key={entry.run.id} entry={entry} project={owner} across={!project} now={now} />
            );
          })}
        </ul>
      )}
    </section>
  );
}
