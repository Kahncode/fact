import { useState } from "react";

import type { Schemas } from "@/api/client";
import { SpreadChart } from "@/components/insights/spread-chart";
import { Segmented } from "@/components/ui/segmented";
import type { VersionLine } from "@/lib/workflow-versions";

// How long a run takes (docs/spec/11-ui-and-notifications.md, Workflow dashboard): one chart, three views of it
// (never two y-axes): Total time (start to end, every wait included), Machine time (while its steps run) and Waiting
// for you (while a question, gate or review waits on a person), each day the runs that ended that day.

type TimeDay = Schemas["TimeDay"];

const VIEWS = [
  { id: "total", label: "Total time", field: "total_seconds" },
  { id: "machine", label: "Machine time", field: "machine_seconds" },
  { id: "waiting", label: "Waiting for you", field: "waiting_seconds" },
] as const;

type View = (typeof VIEWS)[number]["id"];

export function RunTimeChart({
  days,
  versions,
  picked,
  highlight,
  onPickVersion,
}: {
  days: readonly TimeDay[];
  versions: readonly VersionLine[];
  picked: number | undefined;
  highlight: ((day: string) => boolean) | undefined;
  onPickVersion: (version: number) => void;
}) {
  const [view, setView] = useState<View>("total");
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
