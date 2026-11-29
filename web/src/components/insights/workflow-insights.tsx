import type { Schemas } from "@/api/client";
import { StagesTable } from "@/components/insights/stages";
import { RunGraph } from "@/components/run/run-graph";
import { formatShare, stageLines } from "@/lib/insights";

type WorkflowInsights = Schemas["WorkflowInsights"];
type Stage = Schemas["ManifestStage"];

// The per-workflow view (docs/spec/11-ui-and-notifications.md, Pages, refined: Workflows): the workflow's stage graph
// with cost, time, attempts and failure rate on each stage, the same numbers as a table, and the builds that ran it.

/** The latest manifest, else the stages the window's runs ran, in the API's order. */
function manifestOf(insights: WorkflowInsights): Stage[] {
  if (insights.manifest) return insights.manifest;
  return insights.stages.map((stage) => ({
    id: stage.stage_id,
    label: stage.label,
    kind: "agent",
  }));
}

function BuildsTable({ builds }: { builds: WorkflowInsights["builds"] }) {
  if (builds.length === 0) {
    return <p className="text-sm text-muted-foreground">No build ran it in this range.</p>;
  }
  const cell = "py-1.5 pr-4 text-right";
  return (
    <div className="overflow-x-auto">
      <table aria-label="Builds" className="w-full text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr>
            <th className="py-1.5 pr-4 font-normal">Build</th>
            <th className={`${cell} font-normal`}>Runs</th>
            <th className={`${cell} font-normal`}>Finished</th>
            <th className={`${cell} font-normal`}>Success rate</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {builds.map((build) => (
            <tr key={build.worker_version ?? ""} className="border-t">
              <th scope="row" className="py-1.5 pr-4 text-left font-normal">
                {build.worker_version ?? <span className="font-sans">Not recorded</span>}
              </th>
              <td className={cell}>{build.runs}</td>
              <td className={cell}>{build.finished}</td>
              <td className={cell}>{formatShare(build.success_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function WorkflowInsightsView({ insights, now }: { insights: WorkflowInsights; now: Date }) {
  const annotations = Object.fromEntries(
    insights.stages.map((stage) => [stage.stage_id, stageLines(stage)]),
  );
  return (
    <>
      <p className="text-sm text-muted-foreground">
        <span className="font-mono font-bold text-foreground">{insights.runs}</span>{" "}
        {insights.runs === 1 ? "run" : "runs"} of {insights.workflow_type} in this range
      </p>
      <RunGraph manifest={manifestOf(insights)} now={now} annotations={annotations} />
      <section aria-labelledby="workflow-stages" className="flex flex-col gap-2">
        <h2 id="workflow-stages" className="text-lg font-semibold">
          Per stage
        </h2>
        <StagesTable stages={insights.stages} />
      </section>
      <section aria-labelledby="workflow-builds" className="flex flex-col gap-2">
        <h2 id="workflow-builds" className="text-lg font-semibold">
          Builds
        </h2>
        <BuildsTable builds={insights.builds} />
      </section>
    </>
  );
}
