import type { Task } from "@/api/task-queries";
import { Priority } from "@/components/tasks/task-bits";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Column } from "@/lib/table";
import { shortKey } from "@/lib/task-key";

// What a task's item shows in the Tasks tab's lists on a narrow window (docs/design/patterns.md, The narrow layout) that
// no column of the view's table does. Its line is its status, its key, its priority, what its view adds, and its runs
// added up. Its type is left out: it is in the filters and on the task's page.

/** "2 runs, 18m, $1.75+?", nothing for a task that never ran. */
export function runTotalsText(totals: Task["totals"]): string | null {
  if (!totals?.runs) return null;
  const runs = `${String(totals.runs)} run${totals.runs === 1 ? "" : "s"}`;
  const cost = `${formatUsd(totals.cost_usd)}${totals.cost_unknown_steps > 0 ? "+?" : ""}`;
  return `${runs}, ${formatDuration(totals.machine_seconds)}, ${cost}`;
}

/** The task's key, short, on the line alone: the table shows it over the title. */
export function keyItem<T>(taskOf: (row: T) => Task): Column<T> {
  return {
    id: "key",
    header: "Key",
    cell: (row) => <span className="font-mono">{shortKey(taskOf(row).key)}</span>,
    item: 2,
    itemOnly: true,
  };
}

/** The priority and the runs' totals on the line alone, for a view whose table has no such columns. */
export function fieldItems<T>(taskOf: (row: T) => Task): Column<T>[] {
  return [
    {
      id: "priority",
      header: "Priority",
      cell: (row) => <Priority task={taskOf(row)} />,
      item: 3,
      itemOnly: true,
    },
    {
      id: "runs",
      header: "Runs",
      cell: (row) => runTotalsText(taskOf(row).totals),
      item: 9,
      itemOnly: true,
    },
  ];
}
