import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import type { InFlight } from "@/components/home/home-data";
import { Dot, HomeRow, ProjectChip } from "@/components/home/home-row";
import { HOME_SHOWN } from "@/components/home/section";
import { TaskLink } from "@/components/links";
import { apiDate, formatDuration } from "@/lib/format";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";

// Home's Running and Paused (docs/spec/ui-home.md, Home): the tasks with a run going, one row per task with what
// its run does now, or what paused it, and for how long it has gone; a row opens the task's page. A project's Queue lists every one.

function status(entry: InFlight): Status {
  if (entry.run.paused) return "paused";
  if (entry.needsYou || entry.doing.startsWith("Waiting")) return "waiting";
  return entry.doing === "Starting" ? "queued" : "running";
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
      marker={<Dot status={status(entry)} />}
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

/** The first rows of a list of tasks with a run going (`HOME_SHOWN`), each naming its project when `across`. */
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
