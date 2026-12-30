import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Markdown } from "@/components/markdown";
import type { TurnStep } from "@/components/plan/step-link";
import { TurnWorkView } from "@/components/plan/turn-work";
import { StatusDot } from "@/components/ui/status-dot";
import { countTasks } from "@/lib/background-work";
import { ReplyContext } from "@/lib/chat-files";
import { formatDuration } from "@/lib/format";
import { pauseText } from "@/lib/run-wait";
import { phaseLabel, type SessionPhase } from "@/lib/session-phase";
import { useSessionCopy } from "@/lib/session-variant";
import { useNow } from "@/lib/use-now";
import { useTurn } from "@/lib/use-turn";

// The agent's turn while it runs (docs/spec/ui-chats.md, What a person always knows): shown at once on Send, before the
// API answers, as "Thinking…" with its seconds counting, unless it waits for something real (a runner slot, the
// workspace, the draft: `SessionStatus.phase`), or is paused, which it says with why and no seconds. Once its step runs, its transcript is followed live (`useTurn`): what
// it does, folded into one line as an ended turn's is, with the call it waits on under it, and its reply growing as its
// text deltas arrive, laid out as the conversation's agent turn that replaces it once the turn records the reply, so
// the text stays in place.

type Run = Schemas["RunDetail"];
type Pause = Schemas["RunPause"];

/** Who answers, and where the turn is, with its seconds. */
function Heading({ doing, since }: { doing: string; since: number }) {
  const copy = useSessionCopy();
  const current = useNow();
  return (
    <>
      <b className="text-sm font-medium">{copy.agent}</b>
      <span className="flex items-center gap-2 text-sm font-medium">
        <StatusDot status="running" size={8} pulse />
        <span>{doing}…</span>
        <span className="font-mono text-xs font-normal text-muted-foreground tabular-nums">
          {formatDuration((current.getTime() - since) / 1000)}
        </span>
      </span>
    </>
  );
}

/** A paused chat's heading: what paused it, nothing counting. */
function PausedHeading({ pause }: { pause: Pause }) {
  const copy = useSessionCopy();
  return (
    <>
      <b className="text-sm font-medium">{copy.agent}</b>
      <span className="flex flex-wrap items-center gap-x-2 text-sm font-medium">
        <StatusDot status="paused" size={8} />
        Paused
        <span className="text-xs font-normal wrap-anywhere text-muted-foreground">
          {pauseText(pause)}
        </span>
      </span>
    </>
  );
}

/** The turn once its step runs; only background work left, its heading says what it waits for. */
function Streamed({
  step,
  project,
  doing,
  since,
  paused,
}: {
  step: TurnStep;
  project: string;
  doing: string;
  since: number;
  paused: Pause | undefined;
}) {
  const { work, cwd } = useTurn(step, false);
  const running = work.background.filter((task) => task.status === "running");
  return (
    <>
      {paused ? (
        <PausedHeading pause={paused} />
      ) : (
        <Heading
          doing={work.waiting ? `Waiting for ${countTasks(running)}` : doing}
          since={since}
        />
      )}
      <TurnWorkView project={project} step={step} work={work} cwd={cwd} live />
      {work.reply && (
        <ReplyContext value="streaming">
          <Markdown text={work.reply} reading={false} project={project} />
        </ReplyContext>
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
  startedAt,
  project,
  phase,
  starting = false,
  paused,
}: {
  /** The running run; none while the message is still being sent. */
  run: Run | undefined;
  stageId: string | undefined;
  /** Where the turn is; none from a workflow that does not say. */
  phase?: SessionPhase | null | undefined;
  /** The chat is being started: its agent has not replied yet. */
  starting?: boolean;
  /** What paused the chat: it says so and why, in place of where the turn is. */
  paused?: Pause | undefined;
  /** When the conversation's last message was recorded: a step started before it is an earlier turn's. */
  since?: string | undefined;
  /** When the person's message started the turn: its seconds count from there, else from when it showed. */
  startedAt?: string | undefined;
  project: string;
}) {
  const [shown] = useState(() => new Date().getTime());
  const step = run && stageId ? turnStep(run, stageId, since) : undefined;
  const doing = phaseLabel(phase, starting);
  const from = startedAt ? Math.min(Date.parse(startedAt), shown) : shown;
  return (
    <li aria-live="polite" className="flex max-w-[72ch] flex-col gap-1">
      {step ? (
        <Streamed step={step} project={project} doing={doing} since={from} paused={paused} />
      ) : paused ? (
        <PausedHeading pause={paused} />
      ) : (
        <Heading doing={doing} since={from} />
      )}
    </li>
  );
}
