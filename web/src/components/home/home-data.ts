import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { activeRunsQuery } from "@/api/home-queries";
import { pauseWords } from "@/lib/run-wait";

// What Home's Running and Paused read of the runs (docs/spec/ui-home.md, Home).

type Run = Schemas["RunRow"];

/** One task in flight: its newest run going, and what that run does now, in a few words. */
export interface InFlight {
  run: Run;
  doing: string;
  needsYou: boolean;
}

function doing(run: Run, needsYou: boolean): string {
  if (needsYou) return "Waiting for you";
  if (run.paused) return pauseWords(run.paused);
  if (run.status === "queued" || !run.current_stage) return "Starting";
  if (run.current_stage.id === "wait_for_review") return "Waiting for review";
  return run.current_stage.label;
}

/** The runs going, one row per task (its newest run), each with what it does. */
function inFlight(runs: readonly Run[]): InFlight[] {
  const seen = new Set<string>();
  const found: InFlight[] = [];
  for (const run of runs) {
    const key = run.task_key.toLowerCase();
    if (run.status === "finished" || seen.has(key)) continue;
    seen.add(key);
    const needsYou = run.needs_you;
    found.push({ run, doing: doing(run, needsYou), needsYou });
  }
  return found;
}

/**
 * The tasks running in `project` or in every project and those whose run is paused, apart, but those waiting on you
 * (Needs you lists them), and the runs' query.
 */
export function useRunning(project: string | undefined) {
  const runs = useQuery(activeRunsQuery(project));
  const rows = inFlight(runs.data ?? []).filter((entry) => !entry.needsYou);
  return {
    runs,
    running: rows.filter((entry) => !entry.run.paused),
    paused: rows.filter((entry) => entry.run.paused),
  };
}
