import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import type { Schemas } from "@/api/client";
import { liveStatusQuery, runQuery } from "@/api/run-queries";
import { RunNeedsYou } from "@/components/needs-you/run-needs";
import { QueuedInstructions } from "@/components/run/run-actions";
import { useRunActions } from "@/components/run/use-run-actions";
import { RunAgain } from "@/components/run/run-again";
import { RunColumn } from "@/components/run/run-column";
import { RunHeader } from "@/components/run/run-header";
import { StepLayout } from "@/components/run/step-layout";
import { StepPage } from "@/components/run/step-page";
import { StepPanel } from "@/components/run/step-panel";
import { PAGE_CLASSES } from "@/lib/page";
import { ownerOf } from "@/lib/folded-steps";
import { stageLabels, stepLabel } from "@/lib/step-order";
import { queuedInstructions } from "@/lib/steering";
import { ErrorState, Loading } from "@/components/states";
import { shortKey } from "@/lib/task-key";
import { scopeOf, TaskTextScopeContext } from "@/lib/task-text-scope";
import { cn } from "@/lib/utils";
import { useNow } from "@/lib/use-now";
import { useNarrow, useNarrowFrame, type NarrowFrame } from "@/lib/narrow";
import { useRemember } from "@/lib/recent";

type Run = Schemas["RunDetail"];

// The run page at `/<project>/runs/<id>` (docs/spec/ui-runs.md, Run detail): outcome and outputs first, its actions at
// the header's right, then its main column (`RunColumn`). The selected step attempt is in the URL (`?step=<id>`), so a
// link opens it. From 1024 px it opens in its panel; with it open the page splits across the whole window
// (`StepLayout`), and closing it (its button, Escape, or a click on its node or row again) brings the page back to its
// usual width. Below, it opens full screen in the page's place (`StepPage`), with Back to the run.

const PAGE = "flex flex-col gap-6 py-6 sm:py-8";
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

/** The narrow layout's frame: Back to Runs, or with a step open to the run, the step named and no bottom bar. */
function frameOf(
  run: Run,
  project: string | undefined,
  step: Schemas["StepOut"] | undefined,
): NarrowFrame {
  if (!project) return {};
  if (!step) return { back: { label: "Runs", to: "/projects/$project/runs", params: { project } } };
  return {
    back: {
      label: "the run",
      to: "/projects/$project/runs/$runId",
      params: { project, runId: run.id },
      inPlace: true,
    },
    title: stepLabel(ownerOf(run, step), stageLabels(run)),
    line: `${project} · ${shortKey(run.task_key)}`,
    bottomBar: false,
  };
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
  const actions = useRunActions(run, project);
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
  const narrow = useNarrow();
  const selected = run.steps.find((candidate) => candidate.id === step);
  useNarrowFrame(frameOf(run, project, selected));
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
  // on a narrow window Back closes it, and Escape is its sheets'
  useEscapeCloses(selected !== undefined && !narrow, close);
  const page = (
    <>
      <RunHeader
        run={run}
        live={live.data}
        project={project}
        now={now}
        actions={actions.actions}
        second={actions.second}
        more={actions.more}
        below={actions.panel}
      />
      <RunNeedsYou run={run} project={project} />
      <RunAgain run={run} project={project} />
      <QueuedInstructions instructions={queuedInstructions(live.data)} />
      <RunColumn run={run} project={project} now={now} selected={selected} onSelect={toggle} />
    </>
  );
  const steering = live.data?.steering;
  if (narrow)
    return (
      <>
        {/* hidden, not gone, under an open step: Back finds the switch, the folds and a form's text as they were */}
        <main hidden={selected !== undefined} className={cn(PAGE, PAGE_CLASSES.wide)}>
          {page}
        </main>
        {selected && (
          <StepPage
            run={run}
            step={selected}
            now={now}
            project={project}
            steering={steering}
            onSelect={select}
          />
        )}
      </>
    );
  return (
    <StepLayout
      className={PAGE}
      main={page}
      open={selected !== undefined}
      panel={
        shown && (
          <StepPanel
            run={run}
            step={shown}
            now={now}
            project={project}
            steering={steering}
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
        <ErrorState
          message="Could not load the run"
          error={run.error}
          onRetry={() => void run.refetch()}
        />
      </main>
    );
  }
  return (
    <TaskTextScopeContext value={scopeOf(project, run.data.task_key)}>
      <RunBody run={run.data} project={project} step={step} onStepChange={onStepChange} />
    </TaskTextScopeContext>
  );
}
