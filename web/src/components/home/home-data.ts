import { useQuery, useQueryClient } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { firstTasksQuery } from "@/api/task-list-queries";
import { HOME_SHOWN } from "@/components/home/section";
import { RUNNER_POLL_MS, SAFETY_NET_MS } from "@/lib/refresh-times";
import { pauseWords } from "@/lib/run-wait";

// What Home's Running and Paused read of the tasks (docs/spec/ui-home.md, Home).

type Task = Schemas["TaskOut"];
type Run = NonNullable<Task["last_run"]>;

/** One task in flight: its run going, and what that run does now, in a few words. */
export interface InFlight {
  task: Task;
  /** None while the task's own newest run is not the one going. */
  run: Run | undefined;
  doing: string;
}

function doing(run: Run | undefined): string {
  if (run?.paused) return pauseWords(run.paused);
  if (!run?.stage || run.status === "queued") return "Starting";
  if (run.waiting_for === "review") return "Waiting for review";
  return run.stage.label;
}

function inFlight(task: Task): InFlight {
  const run = task.last_run?.status === "finished" ? undefined : (task.last_run ?? undefined);
  return { task, run, doing: doing(run) };
}

/** The first tasks of a group of the Queue with a run going, but those waiting on a person, and how many there are. */
export function inFlightQuery(project: string, group: "running" | "paused") {
  return firstTasksQuery(project, { queue_group: group, needs_you: false }, HOME_SHOWN);
}

/** The project's tasks running and those whose run is paused, apart: the Inbox has those waiting on a person. */
export function useInFlight(project: string) {
  const client = useQueryClient();
  const queries = [inFlightQuery(project, "running"), inFlightQuery(project, "paused")] as const;
  // No hint tells that a machine went silent, which moves a task from one list to the other: both are polled while
  // either has a task.
  const refetchInterval = () =>
    queries.some(({ queryKey }) => client.getQueryData(queryKey)?.total)
      ? RUNNER_POLL_MS
      : SAFETY_NET_MS;
  const running = useQuery({ ...queries[0], refetchInterval });
  const paused = useQuery({ ...queries[1], refetchInterval });
  return {
    reads: [running, paused],
    running: { rows: (running.data?.tasks ?? []).map(inFlight), total: running.data?.total ?? 0 },
    paused: { rows: (paused.data?.tasks ?? []).map(inFlight), total: paused.data?.total ?? 0 },
  };
}
