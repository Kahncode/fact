import { useMemo } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { Markdown } from "@/components/markdown";
import { NoticeRow } from "@/components/output/notice-row";
import { useOutputStream, type StepAttempt } from "@/lib/output-stream";
import { phaseLabel, type SessionPhase } from "@/lib/session-phase";
import { useSessionCopy } from "@/lib/session-variant";
import { buildTranscript, parseEvent, type Item } from "@/lib/transcript";

// The planner's turn while it runs: where it is (`SessionStatus.phase`: the slot, the workspace, the agent starting,
// its first words, the checkpoint), then its step's transcript followed live (`useOutputStream`), shown as the tools
// it uses and, once it writes, its reply growing as its text deltas arrive, laid out as the conversation's agent
// message that replaces it once the turn records the reply, so the text stays where it is. What happens to the session
// meanwhile (a compaction, a rate limit, a retry) shows as its notice row among the last few things it did.

type Run = Schemas["RunDetail"];

const SHOWN = 4; // the last few things it did

/** What to show: the text it is writing once it writes after its last tool call, else the last few things it did. */
function shown(items: readonly Item[]): Item[] {
  const last = items.at(-1);
  return last?.itemType === "text" && last.role === "agent" ? [last] : items.slice(-SHOWN);
}

function Streamed({ step, project }: { step: StepAttempt; project: string | undefined }) {
  const output = useOutputStream(step, "transcript", parseEvent);
  const agent = useMemo(() => buildTranscript(output.items, output.count), [output]);
  return (
    <>
      {shown(agent.items).map((item) =>
        item.itemType === "text" && item.role === "agent" ? (
          <Markdown key={item.key} text={item.text} reading={false} project={project} />
        ) : item.itemType === "notice" ? (
          <NoticeRow key={item.key} notice={item.notice} className="py-0" />
        ) : item.itemType === "work" ? (
          <p key={item.key} className="font-mono text-xs text-muted-foreground">
            {item.calls.map((call) => call.name).join(" · ")}
          </p>
        ) : null,
      )}
    </>
  );
}

/** The turn's step: the stage's last one started after the conversation's last message (none once it replied). */
function turnStep(run: Run, stageId: string, since: string | undefined) {
  const after = since === undefined ? -Infinity : Date.parse(since);
  return run.steps.findLast(
    (each) =>
      each.stage_id === stageId &&
      each.started_at !== null &&
      (each.status === "running" || Date.parse(each.started_at) > after),
  );
}

export function LiveTurn({
  run,
  stageId,
  since,
  project,
  phase,
}: {
  run: Run;
  stageId: string;
  /** Where the turn is; none from a workflow that does not say. */
  phase?: SessionPhase | null | undefined;
  /** When the conversation's last message was recorded: a step started before it is an earlier turn's. */
  since?: string | undefined;
  project?: string | undefined;
}) {
  const step = turnStep(run, stageId, since);
  const copy = useSessionCopy();
  return (
    <li aria-live="polite" className="flex max-w-[72ch] flex-col gap-1">
      <span className="flex items-baseline gap-2 text-sm">
        <b className="font-medium">{copy.agent}</b>
        <span className="inline-flex items-center gap-1 self-center text-xs text-muted-foreground">
          <Icon name="agent" />
          {phaseLabel(phase, copy.agent)}…
        </span>
      </span>
      {step && <Streamed step={step} project={project} />}
    </li>
  );
}
