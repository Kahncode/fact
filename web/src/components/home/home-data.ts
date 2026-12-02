import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { activeRunsQuery } from "@/api/home-queries";
import { notificationsQuery } from "@/api/queries";
import { useReadOnly } from "@/lib/access";
import { groupRows, INFORMS, type InboxRow, type Notification } from "@/components/inbox/model";

// What Home's Needs you and Running read of the notifications and the runs (docs/spec/11-ui-and-notifications.md,
// Home). What only informs (a run finished or failed, a step's notice, a usage pause) is not asked of you.

type Run = Schemas["RunRow"];

const LIMIT = 200;

/** The unresolved notifications of `project` or every project. */
export function useOpenNotifications(project: string | undefined) {
  // a public view has no notifications (`@/lib/access`)
  const readOnly = useReadOnly();
  return useQuery({
    ...notificationsQuery({ resolved: "false", limit: LIMIT, ...(project && { project }) }),
    enabled: !readOnly,
  });
}

/** The rows that need a person, one per task, newest first, as the inbox groups them. */
export function needsYouRows(items: readonly Notification[]): InboxRow[] {
  return groupRows(items.filter((item) => !INFORMS.has(item.kind)));
}

/** One task in flight: its newest run going, and what that run does now, in a few words. */
export interface InFlight {
  run: Run;
  doing: string;
  needsYou: boolean;
}

function doing(run: Run, paused: boolean, needsYou: boolean): string {
  if (paused) return "Paused on usage limit";
  if (needsYou) return "Waiting for you";
  if (run.status === "queued" || !run.current_stage) return "Starting";
  if (run.current_stage.id === "wait_for_review") return "Waiting for review";
  return run.current_stage.label;
}

/** The runs going, one row per task (its newest run), each with what it does; `items` are the open notifications. */
export function inFlight(runs: readonly Run[], items: readonly Notification[]): InFlight[] {
  const paused = new Set(
    items.filter((item) => item.kind === "usage_wait").map((item) => item.run_id),
  );
  const waiting = new Set(
    needsYouRows(items).flatMap((row) => (row.taskKey ? [row.taskKey.toLowerCase()] : [])),
  );
  const seen = new Set<string>();
  const found: InFlight[] = [];
  for (const run of runs) {
    const key = run.task_key.toLowerCase();
    if (run.status === "finished" || seen.has(key)) continue;
    seen.add(key);
    const needsYou = waiting.has(key);
    found.push({ run, doing: doing(run, paused.has(run.id), needsYou), needsYou });
  }
  return found;
}

/** The tasks running in `project` or in every project, but those waiting on you (Needs you lists them), and the runs' query. */
export function useRunning(project: string | undefined) {
  const runs = useQuery(activeRunsQuery(project));
  const open = useOpenNotifications(project);
  const rows = inFlight(runs.data ?? [], open.data ?? []).filter((entry) => !entry.needsYou);
  return { runs, rows };
}
