import type { Schemas } from "@/api/client";
import { formatDuration, formatUsd } from "@/lib/format";
import { failingStages, failureRate, formatCost, formatShare } from "@/lib/insights";

type StageInsight = Schemas["StageInsight"];

// Per-stage numbers (docs/spec/11-ui-and-notifications.md, Insights): cost and machine time per stage, attempts and
// retries, and where runs fail. Cost and time count finished steps only; a cost some steps did not report ends in `+`.

const cell = "py-1.5 pr-4 text-right";

export function StagesTable({ stages }: { stages: readonly StageInsight[] }) {
  if (stages.length === 0) {
    return <p className="text-sm text-muted-foreground">No stage ran in this range.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table aria-label="Stages" className="w-full text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr>
            <th className="py-1.5 pr-4 font-normal">Stage</th>
            <th className={`${cell} font-normal`}>Runs</th>
            <th className={`${cell} font-normal`}>Attempts</th>
            <th className={`${cell} font-normal`}>Retries</th>
            <th className={`${cell} font-normal`}>Cost</th>
            <th className={`${cell} font-normal`}>Cost per run</th>
            <th className={`${cell} font-normal`}>Time</th>
            <th className={`${cell} font-normal`}>Time per run</th>
            <th className={`${cell} font-normal`}>Failed runs</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {stages.map((stage) => (
            <tr key={stage.stage_id} className="border-t">
              <th scope="row" className="py-1.5 pr-4 text-left font-sans font-medium">
                {stage.label}
              </th>
              <td className={cell}>{stage.runs}</td>
              <td className={cell}>{stage.attempts}</td>
              <td className={cell}>{stage.retries}</td>
              <td className={cell}>{formatCost(stage.cost_usd, stage.cost_unknown_steps)}</td>
              <td className={cell}>{formatUsd(stage.cost_per_run_usd)}</td>
              <td className={cell}>{formatDuration(stage.machine_seconds)}</td>
              <td className={cell}>{formatDuration(stage.machine_seconds_per_run)}</td>
              <td className={cell}>
                {stage.failed_runs} ({formatShare(failureRate(stage))})
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Where runs fail: one bar per stage some run failed at, longest first, each labelled with its count. */
export function WhereRunsFail({ stages }: { stages: readonly StageInsight[] }) {
  const failing = failingStages(stages);
  const most = failing[0]?.failed_runs ?? 0;
  return (
    <section aria-labelledby="where-runs-fail" className="flex flex-col gap-2">
      <h2 id="where-runs-fail" className="text-lg font-semibold">
        Where runs fail
      </h2>
      {failing.length === 0 ? (
        <p className="text-sm text-muted-foreground">No run failed in this range.</p>
      ) : (
        <ul aria-label="Failed runs by stage" className="flex flex-col gap-1.5">
          {failing.map((stage) => (
            <li
              key={stage.stage_id}
              aria-label={`${stage.label}: ${String(stage.failed_runs)} failed`}
              className="grid grid-cols-[10rem_1fr] items-center gap-3 text-sm"
            >
              <span className="truncate">{stage.label}</span>
              <span className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="h-3 rounded-r-sm bg-chart-failed"
                  style={{ width: `${String((stage.failed_runs / most) * 80)}%` }}
                />
                <span className="font-mono font-bold">{stage.failed_runs}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
