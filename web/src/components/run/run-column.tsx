import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { runMovesQuery } from "@/api/run-queries";
import { AssumptionsSection } from "@/components/run/assumptions";
import { RunGraph } from "@/components/run/run-graph";
import { HandoffNote, PreviousRuns } from "@/components/run/run-history";
import { RunSummary } from "@/components/run/run-summary";
import { ScoresSection } from "@/components/run/scores";
import { StepsList } from "@/components/run/steps-list";
import { StepsTable } from "@/components/run/steps-table";
import { Loading } from "@/components/states";
import { UsageSection } from "@/components/run/usage-tables";
import { FoldedCard } from "@/components/ui/folded-card";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { useNarrow } from "@/lib/narrow";
import { useFirst } from "@/lib/use-first";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The run page's main column (docs/spec/ui-runs.md, Run detail): the graph and the steps table, then what the run left
// (its handoff note, the folded assumptions), its usage and scores, its details (in the window's right margin when it
// has room and no step is open) and the task's earlier runs. On a narrow window the steps or the graph, never both, then
// the same sections as cards, folded but for the note.

interface ColumnProps {
  run: Run;
  project: string | undefined;
  now: Date;
  selected: Step | undefined;
  onSelect: (step: Step) => void;
}

const VIEWS = [
  { id: "steps", label: "Steps" },
  { id: "graph", label: "Graph" },
] as const;

type Moves = Schemas["StageMove"][] | undefined;

/**
 * What the graph draws beside the declarations, as first read for this run: none where the read failed, undefined while
 * it is pending and before the run recorded its stages.
 */
function useRunMoves(run: Run): Moves {
  const { data, isPending } = useQuery(runMovesQuery(run.id, Boolean(run.manifest)));
  return useFirst(run.id, isPending ? undefined : (data ?? []));
}

/** The run's graph, once its moves are read, so they never redraw it under the reader. */
function SettledGraph({
  run,
  moves,
  now,
  selected,
  onSelect,
}: Omit<ColumnProps, "project"> & { moves: Moves }) {
  if (run.manifest && !moves) return <Loading label="Loading the graph…" />;
  return (
    <RunGraph
      manifest={run.manifest}
      moves={moves}
      run={run}
      now={now}
      selected={selected}
      onSelect={onSelect}
    />
  );
}

/** Steps | Graph: the steps first, since a graph on a phone is panned to be read. */
function StepsOrGraph({
  run,
  moves,
  now,
  selected,
  onSelect,
}: Omit<ColumnProps, "project"> & { moves: Moves }) {
  const [view, setView] = useState<"steps" | "graph">("steps");
  return (
    <section aria-label="Run steps" className="flex min-w-0 flex-col gap-3">
      <Segmented
        label="Run view"
        segments={VIEWS}
        value={view}
        onChange={setView}
        className="self-start [&>button]:min-h-10 [&>button]:px-5"
      />
      {view === "steps" ? (
        <StepsList run={run} now={now} onSelect={onSelect} />
      ) : (
        <SettledGraph moves={moves} run={run} now={now} selected={selected} onSelect={onSelect} />
      )}
    </section>
  );
}

/** What the run left, then what it used: the same order at every width. */
function Outcome({ run, project, onSelect }: Pick<ColumnProps, "run" | "project" | "onSelect">) {
  return (
    <>
      {run.handoff_ref && <HandoffNote noteRef={run.handoff_ref} />}
      <AssumptionsSection run={run} />
      <UsageSection run={run} onSelect={onSelect} />
      <ScoresSection runId={run.id} project={project} />
    </>
  );
}

export function RunColumn(props: ColumnProps) {
  const { run, project, now, selected, onSelect } = props;
  const moves = useRunMoves(run);
  if (useNarrow())
    return (
      <div className="flex min-w-0 flex-col gap-3">
        <StepsOrGraph run={run} moves={moves} now={now} selected={selected} onSelect={onSelect} />
        <Outcome run={run} project={project} onSelect={onSelect} />
        <PreviousRuns run={run} project={project} now={now} />
        <FoldedCard title="Details" value={run.workflow_type}>
          <RunSummary run={run} />
        </FoldedCard>
      </div>
    );
  return (
    <div className="relative flex min-w-0 flex-1 flex-col gap-6">
      <SettledGraph moves={moves} run={run} now={now} selected={selected} onSelect={onSelect} />
      <Section id="run-steps" title="Steps">
        <StepsTable run={run} now={now} selected={selected?.id} onSelect={onSelect} />
      </Section>
      <Outcome run={run} project={project} onSelect={onSelect} />
      <RunSummary run={run} beside={selected === undefined} />
      <PreviousRuns run={run} project={project} now={now} />
    </div>
  );
}
