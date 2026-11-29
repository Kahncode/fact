import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { liveStatusQuery, runQuery } from "@/api/run-queries";
import { ClassificationSection } from "@/components/run/classification";
import { QueuedInstructions, RunActions } from "@/components/run/run-actions";
import { RunGraph } from "@/components/run/run-graph";
import { RunHeader } from "@/components/run/run-header";
import { EarlierRuns, HandoffNote } from "@/components/run/run-history";
import { RunSummary } from "@/components/run/run-summary";
import { StepPanel } from "@/components/run/step-panel";
import { StepsTable } from "@/components/run/steps-table";
import { PAGE_CLASSES } from "@/lib/page";
import { ErrorState, Loading } from "@/components/states";
import { cn } from "@/lib/utils";
import { useNow } from "@/lib/use-now";

type Run = Schemas["RunDetail"];

// The run page at `/<project>/runs/<id>` (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail): outcome
// and outputs first, then the actions, the graph and the steps table, the details, and lower the folded
// classification. The selected step attempt is in the URL (`?step=<id>`), so a link opens its side panel.

/** The graph, the steps table and the run's details: the run page's main column. */
function MainColumn({
  run,
  project,
  now,
  selected,
  onSelect,
}: {
  run: Run;
  project: string | undefined;
  now: Date;
  selected: Schemas["StepOut"] | undefined;
  onSelect: (step: Schemas["StepOut"]) => void;
}) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-6">
      <RunGraph
        manifest={run.manifest}
        run={run}
        now={now}
        selected={selected}
        onSelect={onSelect}
      />
      <section aria-labelledby="run-steps" className="flex flex-col gap-2">
        <h2 id="run-steps" className="text-lg font-semibold">
          Steps
        </h2>
        <StepsTable run={run} now={now} selected={selected?.id} onSelect={onSelect} />
      </section>
      <RunSummary run={run} />
      {run.handoff_ref && <HandoffNote noteRef={run.handoff_ref} />}
      <ClassificationSection run={run} />
      <EarlierRuns run={run} project={project} />
    </div>
  );
}

function RunBody({
  run,
  project,
  step,
  onStepChange,
}: {
  run: Run;
  project: string | undefined;
  step: string | undefined;
  onStepChange: (step: string | undefined) => void;
}) {
  const now = useNow();
  const live = useQuery(liveStatusQuery(run.id, run.status !== "finished"));
  const selected = run.steps.find((candidate) => candidate.id === step);
  const select = (chosen: Schemas["StepOut"]) => {
    onStepChange(chosen.id);
  };
  return (
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.wide)}>
      <RunHeader run={run} live={live.data} project={project} now={now} />
      <RunActions run={run} />
      <QueuedInstructions instructions={live.data?.instructions ?? []} />
      {/* The graph fills the width; an opened step's panel sits beside it from 1280 px. */}
      <div className="flex flex-col gap-6 xl:flex-row xl:items-start">
        <MainColumn run={run} project={project} now={now} selected={selected} onSelect={select} />
        {selected && (
          <StepPanel
            run={run}
            step={selected}
            now={now}
            onSelect={select}
            onClose={() => {
              onStepChange(undefined);
            }}
          />
        )}
      </div>
    </main>
  );
}

export function RunPage({
  runId,
  project,
  step,
  onStepChange,
}: {
  runId: string;
  project?: string | undefined;
  step?: string | undefined;
  onStepChange: (step: string | undefined) => void;
}) {
  const run = useQuery(runQuery(runId));
  if (run.isPending) return <Loading label="Loading the run…" />;
  if (run.isError) {
    return (
      <main className={cn("py-6", PAGE_CLASSES.wide)}>
        <ErrorState message="Could not load the run." onRetry={() => void run.refetch()} />
      </main>
    );
  }
  return <RunBody run={run.data} project={project} step={step} onStepChange={onStepChange} />;
}
