import { useQuery } from "@tanstack/react-query";

import { runQuery } from "@/api/queries";
import { RowChips } from "@/components/inbox/chips";
import type { Notification, RunGroup } from "@/components/inbox/model";
import { RelativeTime } from "@/components/relative-time";
import { cn } from "@/lib/utils";

const SEVERITY_DOT: Record<string, string> = {
  error: "bg-status-failed",
  warning: "bg-status-waiting",
  info: "bg-status-running",
};

interface GroupProps {
  group: RunGroup;
  cursor: number | undefined;
  selected: number | undefined;
  onOpen: (item: Notification) => void;
}

function Row({
  item,
  run,
  active,
  opened,
  onOpen,
}: {
  item: Notification;
  run: Parameters<typeof RowChips>[0]["run"];
  active: boolean;
  opened: boolean;
  onOpen: (item: Notification) => void;
}) {
  return (
    <li
      className={cn(
        "flex flex-col gap-1 rounded-md px-2 py-1.5 sm:flex-row sm:items-center sm:gap-3",
        active && "bg-accent",
        opened && "ring-1 ring-sage",
      )}
    >
      <button
        type="button"
        aria-current={opened ? "true" : undefined}
        onClick={() => {
          onOpen(item);
        }}
        className="flex min-w-0 flex-1 items-center gap-2 text-left text-sm focus-visible:outline-none"
      >
        <span
          aria-hidden="true"
          className={cn(
            "size-2 shrink-0 rounded-full",
            SEVERITY_DOT[item.severity] ?? "bg-status-queued",
          )}
        />
        <span className={cn("truncate", item.read_at === null && "font-semibold")}>
          {item.title}
        </span>
      </button>
      <span className="flex shrink-0 items-center gap-2 pl-4 sm:pl-0">
        <RowChips item={item} run={run} />
        <span className="text-xs text-muted-foreground">
          <RelativeTime value={item.created_at} />
        </span>
      </span>
    </li>
  );
}

/** One run's notifications under its task key; the run is read once for its PRs and issue. */
export function RunGroupView({ group, cursor, selected, onOpen }: GroupProps) {
  const run = useQuery({ ...runQuery(group.runId ?? ""), enabled: group.runId !== null });
  const heading = run.data?.task_key ?? (group.runId ? "Run" : "Factory");
  return (
    <li className="flex flex-col gap-0.5">
      <h3 className="px-2 font-mono text-xs text-muted-foreground">{heading}</h3>
      <ul aria-label={heading} className="flex flex-col">
        {group.items.map((item) => (
          <Row
            key={item.id}
            item={item}
            run={run.data}
            active={item.id === cursor}
            opened={item.id === selected}
            onOpen={onOpen}
          />
        ))}
      </ul>
    </li>
  );
}
