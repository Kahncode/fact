import type { InFlight } from "@/components/home/home-data";
import { Dot, HomeRow } from "@/components/home/home-row";
import { TaskLink } from "@/components/links";
import { elapsedSeconds, formatDuration } from "@/lib/format";
import { useNow } from "@/lib/use-now";
import type { Status } from "@/lib/status";

// Home's Running and Paused (docs/spec/ui-home.md, Home): the tasks with a run going, one row per task with what
// its run does now, or what paused it, and for how long it has gone; a row opens the task's page.

function status({ run, doing }: InFlight): Status {
  if (run?.paused) return "paused";
  if (doing.startsWith("Waiting")) return "waiting";
  return doing === "Starting" ? "queued" : "running";
}

function Row({ entry, project, now }: { entry: InFlight; project: string; now: Date }) {
  const { task, run } = entry;
  const seconds = elapsedSeconds(run?.started_at ?? run?.created_at, null, now);
  return (
    <HomeRow
      marker={<Dot status={status(entry)} />}
      title={task.title || task.key}
      sub={
        <>
          <TaskLink project={project} taskKey={task.key} url={task.url} short row inline />
          <span>{entry.doing}</span>
        </>
      }
      right={seconds !== null && <span className="font-mono">{formatDuration(seconds)}</span>}
    />
  );
}

/** A list of the project's tasks with a run going. */
export function RunningRows({
  rows,
  project,
  label,
}: {
  rows: readonly InFlight[];
  project: string;
  label: string;
}) {
  const now = useNow(30_000);
  return (
    <ul aria-label={label} className="flex flex-col">
      {rows.map((entry) => (
        <Row key={entry.task.key} entry={entry} project={project} now={now} />
      ))}
    </ul>
  );
}
