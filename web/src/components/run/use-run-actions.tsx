import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { InstructionForm, StopForm } from "@/components/run/run-actions";
import { Button } from "@/components/ui/button";
import { usePageActions } from "@/lib/page-actions";

type Run = Schemas["RunDetail"];

/**
 * The run's actions, split for its header: the buttons (at the header's right, as every page's actions) and what they
 * open (the form, then the notice it leaves), under the header.
 */
export function useRunActions(run: Run): { buttons: ReactNode; panel: ReactNode } {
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
  const buttons = active && (
    <div className="flex flex-wrap gap-2">
      <Button writes variant="secondary" onClick={addInstruction}>
        <Icon name="instruct" />
        Add instruction
      </Button>
      <Button writes variant="destructive" onClick={stop}>
        <Icon name="stop" />
        Stop
      </Button>
    </div>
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
  return { buttons, panel };
}
