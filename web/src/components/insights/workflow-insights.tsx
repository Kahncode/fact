import { useRef, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { DayCharts } from "@/components/insights/day-charts";
import { HeadlineNumbers } from "@/components/insights/headline";
import { RunCostChart } from "@/components/insights/run-cost-chart";
import { RunTimeChart } from "@/components/insights/run-time-chart";
import { WithSidebar } from "@/components/page";
import { StagePage } from "@/components/insights/stage-page";
import { StagePanel } from "@/components/insights/stage-panel";
import { StagesTable, type StageContext } from "@/components/insights/stages";
import { TokensSection } from "@/components/insights/tokens";
import { VersionBar } from "@/components/insights/version-bar";
import { VersionsTable } from "@/components/insights/versions";
import { RunGraph } from "@/components/run/run-graph";
import { StepLayout } from "@/components/run/step-layout";
import { Heading } from "@/components/ui/heading";
import type { DrillScope } from "@/lib/drill";
import { foldedStages } from "@/lib/folded-steps";
import { DEFAULT_RANGE, RANGE_LABELS, stageLines, type Range } from "@/lib/insights";
import { useNarrow, useNarrowFrame } from "@/lib/narrow";
import { PAGE_CLASSES } from "@/lib/page";
import { stageFrame, useStageLink } from "@/lib/stage-link";
import { useFirst } from "@/lib/use-first";
import type { PanelType } from "@/lib/use-panel-width";
import { newIn, versionCovers, versionLines } from "@/lib/workflow-versions";
import { cn } from "@/lib/utils";

type WorkflowInsights = Schemas["WorkflowInsights"];
type Stage = Schemas["ManifestStage"];
type StageInsight = Schemas["StageInsight"];

// A workflow's dashboard (docs/spec/ui-insights.md, Workflow dashboard), top to bottom: the version bar,
// the headline numbers, how long a run takes, what a run costs, PRs merged and runs per day, the stage graph linked to
// its table, the versions, then the tokens. Picking a stage (its node or its row) opens its panel in the split view; a second click,
// its close button or Escape closes it. On a narrow window it opens full screen in the dashboard's place, with Back.
// Picking a version (the bar, a chart's version line, a Versions row) filters the numbers, the graph, the table and the panel to it, while the charts keep the whole window with its days highlighted.

const STAGE_PANEL: PanelType = { name: "stage panel", storageKey: "fact:stage-panel-width" };

/** The version's manifest, else the stages its runs ran, in the API's order. */
function manifestOf(insights: WorkflowInsights): Stage[] {
  if (insights.manifest) return insights.manifest;
  return insights.stages.map((stage) => ({
    id: stage.stage_id,
    label: stage.label,
    executor: "agent",
    place: "main_path",
    hidden_until_started: false,
  }));
}

const PAGE = "flex flex-col gap-6 py-6 sm:py-8";

/** The stage shown in the panel: the picked one, and the last picked while the panel closes. */
function useShownStage(stages: readonly StageInsight[], picked: string | null) {
  const [last, setLast] = useState(picked);
  if (picked !== null && picked !== last) setLast(picked);
  return stages.find((stage) => stage.stage_id === (picked ?? last));
}

/** Why a stage's change has nothing to compare against: no run in the previous window or version, or no version before. */
function missingChange(version: number | undefined, range: Range, hasPrevious: boolean): string {
  if (version === undefined)
    return `No run reached this stage in the previous ${RANGE_LABELS[range]}`;
  if (version <= 1 || !hasPrevious) return `No version before v${String(version)}`;
  return `No run of v${String(version - 1)} reached this stage`;
}

export interface VersionPick {
  version: number | undefined;
  /** Picks a version or every version; `scroll` brings the page back to its top (a pick further down the page). */
  onVersion: (version: number | undefined, scroll: boolean) => void;
}

export function WorkflowInsightsView({
  insights,
  stale,
  now,
  range,
  header,
  ranges,
  sidebar,
  pick,
  stage,
  onStage,
}: {
  insights: WorkflowInsights;
  /** `insights` is the last pick's answer, shown while this pick's loads. */
  stale: boolean;
  now: Date;
  range: Range;
  /** The page's title, above the version bar. */
  header: ReactNode;
  /** The range switch, at the right of the version bar. */
  ranges: ReactNode;
  /** The tab's left sidebar (`SideNav`), beside the dashboard. */
  sidebar?: ReactNode;
  pick: VersionPick;
  /** The stage whose panel is open. */
  stage?: string | undefined;
  onStage: (stage: string | undefined) => void;
}) {
  const table = useRef<HTMLElement>(null);
  const narrow = useNarrow();
  const link = useStageLink(table, stage ?? null, onStage, narrow);
  const { version } = pick;
  // where its counts link: the project's runs of this workflow and version over the window
  const scope: DrillScope = {
    project: insights.project,
    workflow: insights.workflow_type,
    version,
    range,
  };
  const picked = insights.versions.find((candidate) => candidate.number === version);
  const highlight = picked ? (day: string) => versionCovers(picked, day) : undefined;
  const lines = versionLines(insights.versions, insights.time_days);
  const fromLine = (number: number) => {
    pick.onVersion(number, true);
  };
  const manifest = manifestOf(insights);
  // the moves as the page first read them for this graph, so a refresh never changes its layout
  const drawn = [
    insights.project,
    insights.workflow_type,
    version ?? insights.versions[0]?.number,
    ...manifest.map((s) => s.id),
  ].join();
  const moves = useFirst(drawn, insights.moves, stale);
  const folded = foldedStages(manifest);
  const stages = insights.stages.filter((stage) => !folded.has(stage.stage_id));
  const inManifest = new Set(manifest.map((stage) => stage.id));
  // with every version, the graph and the table are the current version's; the others' stages are listed apart
  const current = stages.filter((stage) => inManifest.has(stage.stage_id));
  const older =
    version === undefined ? stages.filter((stage) => !inManifest.has(stage.stage_id)) : [];
  const context: StageContext = {
    runs: insights.headline.runs,
    missing: missingChange(version, range, Boolean(insights.headline.previous)),
    newIn: (stage) =>
      version === undefined ? newIn(stage, insights.versions, insights.from) : null,
  };
  const annotations = Object.fromEntries(
    current.map((stage) => [stage.stage_id, stageLines(stage)]),
  );
  const shown = useShownStage(insights.stages, link.picked);
  const open = link.picked !== null && shown !== undefined;
  const against =
    version === undefined
      ? `vs previous ${RANGE_LABELS[range]}`
      : insights.headline.previous
        ? `vs v${String(version - 1)}`
        : "no version before";
  useNarrowFrame(
    stageFrame(
      scope,
      insights.workflow_type,
      {
        workflow: insights.workflow_type,
        ...(range !== DEFAULT_RANGE && { range }),
        ...(version !== undefined && { version }),
      },
      open ? shown : undefined,
    ),
  );
  const page = (
    <WithSidebar sidebar={sidebar} title={header}>
      <VersionBar
        ranges={ranges}
        versions={insights.versions}
        picked={version}
        onPick={(number) => {
          pick.onVersion(number, false);
        }}
      />
      <HeadlineNumbers headline={insights.headline} against={against} scope={scope} />
      <RunTimeChart
        days={insights.time_days}
        versions={lines}
        picked={version}
        highlight={highlight}
        onPickVersion={fromLine}
        scope={scope}
      />
      <RunCostChart
        days={insights.time_days}
        versions={lines}
        picked={version}
        highlight={highlight}
        onPickVersion={fromLine}
        scope={scope}
      />
      <DayCharts
        days={insights.days}
        merged={insights.merged_days}
        highlight={highlight}
        scope={scope}
      />
      <RunGraph
        manifest={manifest}
        moves={moves}
        counts={{ runs: insights.version_runs, edges: insights.edges }}
        now={now}
        annotations={annotations}
        link={link}
      />
      <section ref={table} aria-labelledby="workflow-stages" className="flex flex-col gap-2">
        <Heading id="workflow-stages" level="section">
          Stages
        </Heading>
        <StagesTable stages={current} context={context} link={link} />
        {older.length > 0 && (
          <>
            <Heading level="subsection" className="mt-4">
              Not in the current version
            </Heading>
            <StagesTable
              label="Not in the current version"
              stages={older}
              context={context}
              link={link}
            />
          </>
        )}
      </section>
      <section aria-labelledby="workflow-versions" className="flex flex-col gap-2">
        <Heading id="workflow-versions" level="section">
          Versions
        </Heading>
        <VersionsTable versions={insights.versions} picked={version} onPick={fromLine} />
      </section>
      <TokensSection insights={insights} />
    </WithSidebar>
  );
  const panel = shown && (
    <StagePanel
      stage={shown}
      description={manifest.find((declared) => declared.id === shown.stage_id)?.description}
      stages={insights.stages}
      versions={versionLines(insights.versions, shown.days)}
      picked={version}
      highlight={highlight}
      onPickVersion={fromLine}
      onClose={narrow ? undefined : link.close}
      scope={scope}
      now={now}
    />
  );
  if (narrow)
    return (
      <>
        {/* hidden, not gone, under an open stage: Back finds the dashboard as it was */}
        <main hidden={open} className={cn(PAGE, PAGE_CLASSES.wide)}>
          {page}
        </main>
        {open && <StagePage key={shown.stage_id}>{panel}</StagePage>}
      </>
    );
  return (
    <StepLayout className={PAGE} panelType={STAGE_PANEL} open={open} main={page} panel={panel} />
  );
}
