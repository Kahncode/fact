import { useMemo } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { Markdown } from "@/components/markdown";
import { useOutputStream, type StepAttempt } from "@/lib/output-stream";
import { buildTranscript, parseMessage, type Item } from "@/lib/transcript";

// The planner's turn while it runs: its step's transcript followed live (`useOutputStream`), shown as what it says and
// the tools it uses, until the turn records its reply in the conversation.

type Run = Schemas["RunDetail"];

const SHOWN = 4; // the last few things it did

function Streamed({ step }: { step: StepAttempt }) {
  const output = useOutputStream(step, "transcript", parseMessage);
  const agent = useMemo(() => buildTranscript(output.items, output.count), [output]);
  const items: Item[] = agent.items.slice(-SHOWN);
  return (
    <>
      {items.map((item) =>
        item.itemType === "text" && item.role === "agent" ? (
          <Markdown key={item.key} text={item.text} reading={false} />
        ) : item.itemType === "work" ? (
          <p key={item.key} className="font-mono text-xs text-muted-foreground">
            {item.calls.map((call) => call.name).join(" · ")}
          </p>
        ) : null,
      )}
    </>
  );
}

export function LiveTurn({ run, stageId }: { run: Run; stageId: string }) {
  const step = run.steps.findLast((each) => each.stage_id === stageId && each.status === "running");
  return (
    <li
      aria-live="polite"
      className="flex flex-col gap-1 rounded-md border border-dashed px-3 py-2"
    >
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Icon name="agent" />
        Thinking…
      </span>
      {step && <Streamed step={step} />}
    </li>
  );
}
