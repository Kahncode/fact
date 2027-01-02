import { useState } from "react";

import type { Schemas } from "@/api/client";
import { SpreadChart } from "@/components/insights/spread-chart";
import { Segmented } from "@/components/ui/segmented";
import type { DrillScope } from "@/lib/drill";
import type { VersionLine } from "@/lib/workflow-versions";

// How long a run takes (docs/spec/ui-insights.md, Workflow dashboard): one chart, three views of it
// (never two y-axes): Machine time (while its steps run), Total time (start to end, every wait included) and Waiting
// for you (while a question, gate or review waits on a person), each day the finished runs created that day. A day's column
// opens that day's runs, the slowest first, and the Median legend entry the window's.

type TimeDay = Schemas["TimeDay"];

const VIEWS = [
  { id: "machine", label: "Machine time", field: "machine_seconds" },
  { id: "total", label: "Total time", field: "total_seconds" },
  { id: "waiting", label: "Waiting for you", field: "waiting_seconds" },
] as const;

type View = (typeof VIEWS)[number]["id"];

export function RunTimeChart({
  days,
  versions,
  picked,
  highlight,
  onPickVersion,
  scope,
}: {
  days: readonly TimeDay[];
  versions: readonly VersionLine[];
  picked: number | undefined;
  highlight: ((day: string) => boolean) | undefined;
  onPickVersion: (version: number) => void;
  /** The workflow, version and range its links carry. */
  scope: DrillScope;
}) {
  const [view, setView] = useState<View>("machine");
  const field = (VIEWS.find((candidate) => candidate.id === view) ?? VIEWS[0]).field;
  return (
    <SpreadChart
      title="How long a run takes"
      id="run-time"
      days={days.map((day) => ({ day: day.day, spread: day[field], runs: day.runs }))}
      versions={versions}
      picked={picked}
      highlight={highlight}
      onPickVersion={onPickVersion}
      drill={{
        to: (day) => ({
          ...scope,
          filter: { ...(day ? { ended_day: day } : { range_time: "ended" }), sort: "duration" },
        }),
        hint: "slowest runs first",
      }}
      controls={
        <Segmented
          label="Run time"
          segments={VIEWS.map(({ id, label }) => ({ id, label }))}
          value={view}
          onChange={setView}
        />
      }
    />
  );
}
