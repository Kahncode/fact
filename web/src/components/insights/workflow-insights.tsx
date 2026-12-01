import { useEffect, useRef, useState, type RefObject } from "react";

import type { Schemas } from "@/api/client";
import { DayCharts } from "@/components/insights/day-charts";
import { StagesTable } from "@/components/insights/stages";
import { TokensSection } from "@/components/insights/tokens";
import { VersionsTable } from "@/components/insights/versions";
import { RunGraph, type StageLink } from "@/components/run/run-graph";
import { stageLines } from "@/lib/insights";

type WorkflowInsights = Schemas["WorkflowInsights"];
type Stage = Schemas["ManifestStage"];

// A workflow's dashboard (docs/spec/11-ui-and-notifications.md, Pages, refined: Workflows): its PRs merged and runs per
// day, the workflow's stage graph
// with cost, time, attempts and failure rate on each stage, the same numbers as a table (with each stage's tokens), the
// tokens per harness and model, and the workflow versions that ran in the window.
// The graph and the table are linked: pointing at a stage (or focusing its row) lights it in both, and a click on
// either picks it in both and brings its row into view; a second click, or Escape, lets it go.

/** The latest manifest, else the stages the window's runs ran, in the API's order. */
function manifestOf(insights: WorkflowInsights): Stage[] {
  if (insights.manifest) return insights.manifest;
  return insights.stages.map((stage) => ({
    id: stage.stage_id,
    label: stage.label,
    kind: "agent",
  }));
}

/** The stage pointed at and the one picked, shared by the graph and the table. */
function useStageLink(table: RefObject<HTMLElement | null>): StageLink {
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    if (picked === null) return;
    const row = table.current?.querySelector(`[data-stage="${CSS.escape(picked)}"]`);
    row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPicked(null);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [picked, table]);
  return {
    highlighted,
    picked,
    onHover: setHighlighted,
    onPick: (stage) => {
      setPicked((current) => (current === stage ? null : stage));
    },
  };
}

export function WorkflowInsightsView({ insights, now }: { insights: WorkflowInsights; now: Date }) {
  const table = useRef<HTMLElement>(null);
  const link = useStageLink(table);
  const annotations = Object.fromEntries(
    insights.stages.map((stage) => [stage.stage_id, stageLines(stage)]),
  );
  return (
    <>
      <p className="text-sm text-muted-foreground">
        <span className="font-mono font-bold text-foreground">{insights.runs}</span>{" "}
        {insights.runs === 1 ? "run" : "runs"} of {insights.workflow_type} in this range
      </p>
      <DayCharts days={insights.days} merged={insights.merged_days} />
      <RunGraph manifest={manifestOf(insights)} now={now} annotations={annotations} link={link} />
      <section ref={table} aria-labelledby="workflow-stages" className="flex flex-col gap-2">
        <h2 id="workflow-stages" className="text-lg font-semibold">
          Per stage
        </h2>
        <StagesTable stages={insights.stages} link={link} />
      </section>
      <TokensSection insights={insights} />
      <section aria-labelledby="workflow-versions" className="flex flex-col gap-2">
        <h2 id="workflow-versions" className="text-lg font-semibold">
          Versions
        </h2>
        <VersionsTable versions={insights.versions} />
      </section>
    </>
  );
}
