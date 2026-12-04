import { useState, type SyntheticEvent } from "react";

import { Icon } from "@/components/icons";
import { NextRunInstructions } from "@/components/tasks/next-run-instructions";
import { tooLong } from "@/lib/next-run-instructions";
import type { useRunNow } from "@/components/tasks/use-run-now";
import { Button } from "@/components/ui/button";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

type RunNow = ReturnType<typeof useRunNow>;

// Run now's form, under the page's header (docs/spec/11-ui-and-notifications.md, Task detail): the optional
// instructions for the run and Start. Enter starts, so a start with no text stays one key after Run now.

function Form({ runNow }: { runNow: RunNow }) {
  const [text, setText] = useState("");
  const submit = (event?: SyntheticEvent) => {
    event?.preventDefault();
    if (tooLong(text) || runNow.start.isPending) return;
    runNow.begin(text);
  };
  return (
    <form aria-label="Run now" onSubmit={submit} className={cn(CARD, "flex flex-col gap-2 p-3")}>
      <NextRunInstructions value={text} onChange={setText} onEnter={submit} autoFocus />
      <div className="flex gap-2">
        <Button
          writes
          type="submit"
          size="sm"
          disabled={tooLong(text)}
          pending={runNow.start.isPending}
        >
          <Icon name="start" />
          Start
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={runNow.close}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** The form Run now opened, if it did; its text starts empty each time it opens. */
export function RunNowForm({ runNow }: { runNow: RunNow }) {
  return runNow.open ? <Form runNow={runNow} /> : null;
}
