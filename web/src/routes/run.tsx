import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { liveStatusQuery, runQuery } from "@/api/run-queries";
import { ClassificationSection } from "@/components/run/classification";
import { QueuedInstructions, RunActions } from "@/components/run/run-actions";
import { RunGraph } from "@/components/run/run-graph";
import { RunHeader } from "@/components/run/run-header";
import { EarlierRuns, HandoffNote } from "@/components/run/run-history";
import { RunSummary } from "@/components/run/run-summary";
import { RunTimeline } from "@/components/run/run-timeline";
import { StepPanel } from "@/components/run/step-panel";
import { ErrorState, Loading } from "@/components/states";
import { useNow } from "@/lib/use-now";

type Run = Schemas["RunDetail"];

// The run page at `/<project>/runs/<id>` (docs/spec/11-ui-and-notifications.md, Pages, refined: Run detail). The
// selected step attempt is in the URL (`?step=<id>`), so a link opens its side panel.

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
    <main className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8">
      <RunHeader run={run} live={live.data} />
      <RunActions run={run} />
      <QueuedInstructions instructions={live.data?.instructions ?? []} />
      <RunSummary run={run} now={now} />
      <ClassificationSection run={run} />
      <RunGraph manifest={run.manifest} run={run} now={now} selected={selected} onSelect={select} />
      <section className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold">Timeline</h2>
        <RunTimeline run={run} now={now} selected={selected?.id} onSelect={select} />
      </section>
      {run.handoff_ref && <HandoffNote noteRef={run.handoff_ref} />}
      <EarlierRuns run={run} project={project} />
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
      <main className="mx-auto w-full max-w-6xl px-4 py-6">
        <ErrorState message="Could not load the run." onRetry={() => void run.refetch()} />
      </main>
    );
  }
  return <RunBody run={run.data} project={project} step={step} onStepChange={onStepChange} />;
}
