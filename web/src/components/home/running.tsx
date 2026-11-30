import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { useRunning, type InFlight } from "@/components/home/home-data";
import { Dot, HomeRow, ProjectChip } from "@/components/home/home-row";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import { TaskLink } from "@/components/links";
import { ErrorState, Loading } from "@/components/states";
import { apiDate, formatDuration } from "@/lib/format";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";

// Home's Running (docs/spec/11-ui-and-notifications.md, Home): the tasks with a run going, one row per task with what
// its run does now and for how long it has gone; a row opens the task's page. On the user home it is a section of its
// own, across projects, leaving the tasks waiting on you to Needs you; in a project's Queue it lists every one.

function tone(entry: InFlight): string {
  if (entry.needsYou || entry.doing.startsWith("Paused") || entry.doing.startsWith("Waiting")) {
    return "bg-status-waiting";
  }
  return entry.doing === "Starting" ? "bg-status-queued" : "bg-status-running";
}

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
    <HomeRow
      marker={<Dot tone={tone(entry)} />}
      title={run.task_title ?? run.task_key}
      sub={
        <>
          {across && project && <ProjectChip name={project} />}
          <TaskLink project={project} taskKey={run.task_key} url={run.task_url} short row inline />
          <span className={cn(entry.needsYou && "text-status-waiting")}>{entry.doing}</span>
        </>
      }
      right={<span className="font-mono">{formatDuration(seconds)}</span>}
    />
  );
}

/** The first rows of a list of tasks running (`HOME_SHOWN`), each naming its project when `across`. */
export function RunningRows({
  rows,
  project,
  label,
}: {
  rows: readonly InFlight[];
  project: string | undefined;
  label: string;
}) {
  const projects = useQuery({ ...projectsQuery, enabled: !project });
  const names = new Map(projects.data?.map((known) => [known.id, known.name]));
  const now = useNow(30_000);
  return (
    <ul aria-label={label} className="flex flex-col">
      {rows.slice(0, HOME_SHOWN).map((entry) => (
        <Row
          key={entry.run.id}
          entry={entry}
          project={project ?? names.get(entry.run.project_id)}
          across={!project}
          now={now}
        />
      ))}
    </ul>
  );
}

/** The user home's Running: the tasks running in every project, but those waiting on you (under Needs you). */
export function Running() {
  const { runs, rows } = useRunning(undefined);
  const link = { to: "/runs" } as const;
  return (
    <HomeSection id="home-running" title="Running" count={runs.data && rows.length} link={link}>
      {runs.isPending && <Loading label="Loading what runs…" />}
      {runs.isError && (
        <ErrorState message="Could not load the runs." onRetry={() => void runs.refetch()} />
      )}
      {runs.data && rows.length === 0 && (
        <p className="text-sm text-muted-foreground">Nothing is running.</p>
      )}
      {rows.length > 0 && (
        <div className="flex grow flex-col rounded-md border bg-card py-1">
          <RunningRows rows={rows} project={undefined} label="Running" />
          <More hidden={rows.length - HOME_SHOWN} link={link} />
        </div>
      )}
    </HomeSection>
  );
}
