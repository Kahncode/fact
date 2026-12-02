import type { Task } from "@/api/task-queries";
import { RelativeTime } from "@/components/relative-time";
import { KeyValue } from "@/components/ui/key-value";
import { Tooltip } from "@/components/ui/tooltip";
import { describeCron } from "@/lib/cron";

// A scheduled task's schedule (`TaskOut.schedule`), as the Scheduled view and the task's page show it: its cron (always
// UTC) and its next fire, read from its Temporal Schedule or, when Temporal could not be read, computed from the cron.

export type Schedule = NonNullable<Task["schedule"]>;

/** The cron in a monospace face, saying it is UTC, with its plain English reading below. */
export function Cron({ cron }: { cron: string }) {
  const description = describeCron(cron);
  return (
    <span className="inline-flex flex-col">
      <span className="font-mono text-xs whitespace-nowrap">
        {cron} <span className="text-muted-foreground">UTC</span>
      </span>
      {description && <span className="text-xs text-muted-foreground">{description}</span>}
    </span>
  );
}

/** When the schedule fires next; marked when computed from the cron as Temporal could not be read. */
export function NextFire({ schedule }: { schedule: Schedule }) {
  if (!schedule.next_fire) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="inline-flex items-baseline gap-1 whitespace-nowrap">
      <RelativeTime value={schedule.next_fire} />
      {schedule.next_fire_from === "cron" && (
        <Tooltip content="Computed from the cron: its Temporal Schedule could not be read">
          <span tabIndex={0} className="text-xs text-muted-foreground">
            (from the cron)
          </span>
        </Tooltip>
      )}
    </span>
  );
}

/** A scheduled task page's schedule: its cron, its next fire and its file on GitHub, where it changes (through a PR). */
export function ScheduleFacts({ schedule }: { schedule: Schedule }) {
  return (
    <KeyValue
      label="Schedule"
      rows={[
        { key: "Cron", mono: false, value: <Cron cron={schedule.cron} /> },
        { key: "Next fire", mono: false, value: <NextFire schedule={schedule} /> },
        {
          key: "File",
          mono: false,
          value: (
            <a
              href={schedule.file_url}
              target="_blank"
              rel="noreferrer"
              className="font-mono text-xs break-all hover:underline"
            >
              {schedule.file}
            </a>
          ),
        },
      ]}
    />
  );
}
