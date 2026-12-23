import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import type { Schemas } from "@/api/client";
import { liveStatusQuery, runQuery } from "@/api/run-queries";
import { RunNeedsYou } from "@/components/needs-you/run-needs";
import { AssumptionsSection } from "@/components/run/assumptions";
import { QueuedInstructions } from "@/components/run/run-actions";
import { useRunActions } from "@/components/run/use-run-actions";
import { RunAgain } from "@/components/run/run-again";
import { RunGraph } from "@/components/run/run-graph";
import { RunHeader } from "@/components/run/run-header";
import { HandoffNote, PreviousRuns } from "@/components/run/run-history";
import { RunSummary } from "@/components/run/run-summary";
import { ScoresSection } from "@/components/run/scores";
import { StepLayout } from "@/components/run/step-layout";
import { StepPanel } from "@/components/run/step-panel";
import { StepsTable } from "@/components/run/steps-table";
import { UsageSection } from "@/components/run/usage-tables";
import { Section } from "@/components/ui/heading";
import { PAGE_CLASSES } from "@/lib/page";
import { queuedInstructions } from "@/lib/steering";
import { ErrorState, Loading } from "@/components/states";
import { scopeOf, TaskTextScopeContext } from "@/lib/task-text-scope";
import { cn } from "@/lib/utils";
import { useNow } from "@/lib/use-now";
import { useNarrowFrame } from "@/lib/narrow";
import { useRemember } from "@/lib/recent";

type Run = Schemas["RunDetail"];

// The run page at `/<project>/runs/<id>` (docs/spec/ui-runs.md, Run detail: Run detail): outcome
// and outputs first, its actions at the header's right, then the graph, the steps table, their usage and the run's scores, the details
// (in the window's right margin when it has room and no step is open), and lower the folded assumptions. The
// selected step attempt is in the URL (`?step=<id>`), so a link opens its panel; with a step open the page splits across
// the whole window (`StepLayout`). Closing it (its button, Escape, or a click on its node or row again) brings the page
// back to its usual width.

const FIELDS = "input, textarea, select, [contenteditable=true]";

/** Escape closes the open step, unless it is meant for a field or a widget that handled it. */
function useEscapeCloses(open: boolean, close: () => void) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      const { target } = event;
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (target instanceof Element && target.closest(FIELDS)) return;
      close();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close]);
}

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
    <div className="relative flex min-w-0 flex-1 flex-col gap-6">
      <RunGraph
        manifest={run.manifest}
        run={run}
        now={now}
        selected={selected}
        onSelect={onSelect}
      />
      <Section id="run-steps" title="Steps">
        <StepsTable run={run} now={now} selected={selected?.id} onSelect={onSelect} />
      </Section>
      <UsageSection run={run} onSelect={onSelect} />
      <ScoresSection runId={run.id} project={project} />
      <RunSummary run={run} beside={selected === undefined} />
      {run.handoff_ref && <HandoffNote noteRef={run.handoff_ref} />}
      <AssumptionsSection run={run} />
      <PreviousRuns run={run} project={project} now={now} />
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
  const actions = useRunActions(run);
  useNarrowFrame({
    back: project
      ? { label: "Runs", to: "/projects/$project/runs", params: { project } }
      : undefined,
  });
  useRemember(
    project
      ? {
          itemType: "run",
          project,
          id: run.id,
          taskKey: run.task_key,
          taskTitle: run.task_title ?? undefined,
        }
      : undefined,
  );
  const selected = run.steps.find((candidate) => candidate.id === step);
  // the last step opened stays in the panel while it closes
  const [lastStep, setLastStep] = useState(step);
  if (step && step !== lastStep) setLastStep(step);
  const shown = run.steps.find((candidate) => candidate.id === (step ?? lastStep));
  const select = (chosen: Schemas["StepOut"]) => {
    onStepChange(chosen.id);
  };
  const close = () => {
    onStepChange(undefined);
  };
  // the graph's node and the table's row open a step, and close it when it is the open one
  const toggle = (chosen: Schemas["StepOut"]) => {
    onStepChange(chosen.id === selected?.id ? undefined : chosen.id);
  };
  useEscapeCloses(selected !== undefined, close);
  return (
    <StepLayout
      className="flex flex-col gap-6 py-6 sm:py-8"
      main={
        <>
          <RunHeader
            run={run}
            live={live.data}
            project={project}
            now={now}
            actions={actions.actions}
            more={actions.more}
            below={actions.panel}
          />
          <RunNeedsYou run={run} project={project} />
          <RunAgain run={run} project={project} />
          <QueuedInstructions instructions={queuedInstructions(live.data)} />
          <MainColumn run={run} project={project} now={now} selected={selected} onSelect={toggle} />
        </>
      }
      open={selected !== undefined}
      panel={
        shown && (
          <StepPanel
            run={run}
            step={shown}
            now={now}
            project={project}
            steering={live.data?.steering}
            onSelect={select}
            onClose={close}
          />
        )
      }
    />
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
  if (run.isPending) return <Loading label="Loading the run…" size="page" />;
  if (run.isError) {
    return (
      <main className={cn("py-6", PAGE_CLASSES.wide)}>
        <ErrorState message="Could not load the run." onRetry={() => void run.refetch()} />
      </main>
    );
  }
  return (
    <TaskTextScopeContext value={scopeOf(project, run.data.task_key)}>
      <RunBody run={run.data} project={project} step={step} onStepChange={onStepChange} />
    </TaskTextScopeContext>
  );
}
