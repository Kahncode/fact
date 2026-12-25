import { useQuery } from "@tanstack/react-query";

import { benchmarkFillQuery } from "@/api/improve-queries";
import { RelativeTime } from "@/components/relative-time";
import { Callout } from "@/components/ui/callout";

// What the benchmarks still have going (docs/spec/benchmarks.md, The Benchmarks view): how many tasks, how far, and
// what asked for it; nothing once every run ended.

const TRIGGERS: Record<string, string> = {
  config: "Workflow changed",
  fact: "fact updated",
  drift: "Scheduled check",
  run: "Asked by hand",
  compare: "Comparison",
};

export function BenchmarkFill({ project }: { project: string }) {
  const fill = useQuery(benchmarkFillQuery(project)).data;
  if (!fill) return null;
  const why = fill.triggers.map((trigger) => TRIGGERS[trigger] ?? trigger).join(", ");
  return (
    <Callout tone="neutral" role="status" icon="time">
      <strong>
        Running {fill.tasks} {fill.tasks === 1 ? "benchmark" : "benchmarks"}
      </strong>
      : {fill.runs_ended} of {fill.runs} runs done. {why}, <RelativeTime value={fill.started_at} />.
    </Callout>
  );
}
