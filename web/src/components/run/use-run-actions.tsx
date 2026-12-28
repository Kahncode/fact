import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { AddToBenchmarks } from "@/components/improve/add-to-benchmarks";
import { InstructionForm, StopForm } from "@/components/run/run-actions";
import { Button } from "@/components/ui/button";
import { usePageActions } from "@/lib/page-actions";

type Run = Schemas["RunDetail"];

/**
 * The run's actions, split for its header (`DetailHeader`): the main one (Add instruction), `second` (Stop), `more`
 * (Add to benchmarks, when the run's read says so: always behind `⋯`) and what they open (the form, then the notice it
 * leaves), under the header.
 */
export function useRunActions(
  run: Run,
  project: string | undefined,
): { actions: ReactNode; second: ReactNode; more: ReactNode; panel: ReactNode } {
  const [open, setOpen] = useState<"stop" | "instruction" | null>(null);
  const [notice, setNotice] = useState<string>();
  const active = run.status !== "finished";
  const close = (message?: string) => {
    setOpen(null);
    setNotice(message);
  };
  const stop = () => {
    setOpen("stop");
  };
  const addInstruction = () => {
    setOpen("instruction");
  };
  // The header's command box offers Add instruction, never Stop (`page-actions.ts`).
  usePageActions(
    active
      ? [
          {
            id: "run:add-instruction",
            label: "Add instruction",
            detail: run.id,
            run: addInstruction,
          },
        ]
      : [],
  );
  const actions = active && (
    <Button writes variant="secondary" onClick={addInstruction}>
      <Icon name="instruct" />
      Add instruction
    </Button>
  );
  const second = active && (
    <Button writes variant="destructive" onClick={stop}>
      <Icon name="stop" />
      Stop
    </Button>
  );
  const more = project !== undefined && run.can_benchmark && (
    <AddToBenchmarks project={project} taskKey={run.task_key} />
  );
  const panel = (open !== null || notice) && (
    <div className="flex flex-col gap-3">
      {open === "stop" && <StopForm runId={run.id} onDone={close} />}
      {open === "instruction" && <InstructionForm run={run} onDone={close} />}
      {notice && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}
    </div>
  );
  return { actions, second, more, panel };
}
