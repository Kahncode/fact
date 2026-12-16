import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { runQuery } from "@/api/run-queries";
import { Markdown } from "@/components/markdown";
import { StepLink, TurnWorkView, useTurn, type TurnStep } from "@/components/plan/turn-work";
import { RelativeTime } from "@/components/relative-time";
import { useSessionCopy } from "@/lib/session-variant";
import { useSeen } from "@/lib/use-seen";

// A turn the agent ended, in the conversation: what it did (`TurnWorkView`), then its reply, or how it failed. Its
// work is read from its step's transcript once the turn comes near the view, so a long chat reads only what is looked
// at; an earlier session's turn reads its own run for its step.

type Message = Schemas["MessageOut"];
type Run = Schemas["RunDetail"];

/** fact's own message for a turn that ended without a reply (`InteractiveTurnSteps._take`). */
const ENDED = /^The turn ended (\w+): ?([\s\S]*)$/;

/** The outcome and summary of a turn that ended without a reply, from the message saying so; none for any other. */
export function endedTurn(message: Message): { outcome: string; summary: string } | undefined {
  const [, outcome, summary] = (message.author_type === "fact" && ENDED.exec(message.body)) || [];
  return outcome === undefined ? undefined : { outcome, summary: summary ?? "" };
}

/** The step of the turn the message ended: its stage's last one started before it. */
function stepOfTurn(run: Run | undefined, message: Message): TurnStep | undefined {
  const at = Date.parse(message.at);
  const step = run?.steps.findLast(
    (each) =>
      each.stage_id === message.stage_id &&
      each.started_at !== null &&
      Date.parse(each.started_at) <= at,
  );
  return (
    step && { id: step.id, run_id: message.run_id, stage_id: step.stage_id, attempt: step.attempt }
  );
}

function Recorded({ project, step }: { project: string; step: TurnStep }) {
  const { work, cwd } = useTurn(step);
  return <TurnWorkView project={project} step={step} work={work} cwd={cwd} />;
}

function FailedTurn({
  project,
  step,
  outcome,
  summary,
}: {
  project: string;
  step: TurnStep | undefined;
  outcome: string;
  summary: string;
}) {
  const how = outcome.startsWith("failed") ? "failed" : outcome.replaceAll("_", " ");
  return (
    <div
      role="alert"
      className="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-md bg-status-failed/10 px-2 py-1 font-mono text-xs wrap-anywhere text-status-failed"
    >
      <span className="min-w-0">
        <span aria-hidden="true">✕ </span>
        Turn {how}
        {summary && ` · ${summary}`}
      </span>
      {step && <StepLink project={project} step={step} />}
    </div>
  );
}

export function AgentTurn({
  message,
  run,
  project,
}: {
  message: Message;
  /** The conversation's current run; an earlier session's message names its own. */
  run: Run | undefined;
  project: string;
}) {
  const copy = useSessionCopy();
  const { ref, seen } = useSeen<HTMLLIElement>();
  const current = run?.id === message.run_id;
  const earlier = useQuery({ ...runQuery(message.run_id), enabled: seen && !current });
  const step = stepOfTurn(current ? run : earlier.data, message);
  const ended = endedTurn(message);
  return (
    <li ref={ref} className="flex max-w-[72ch] flex-col gap-1">
      <span className="flex items-baseline gap-2 text-sm">
        <b className="font-medium">{copy.agent}</b>
        <span className="text-xs text-muted-foreground">
          <RelativeTime value={message.at} />
        </span>
      </span>
      {seen && step && <Recorded project={project} step={step} />}
      {ended ? (
        <FailedTurn project={project} step={step} {...ended} />
      ) : (
        <Markdown text={message.body} reading={false} project={project} />
      )}
    </li>
  );
}
