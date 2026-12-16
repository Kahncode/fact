import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { Markdown } from "@/components/markdown";
import type { TurnStep } from "@/components/plan/step-link";
import { TurnWorkView } from "@/components/plan/turn-work";
import { useTurn } from "@/lib/use-turn";
import { countTasks } from "@/lib/background-work";
import { phaseLabel, type SessionPhase } from "@/lib/session-phase";
import { useSessionCopy } from "@/lib/session-variant";

// The planner's turn while it runs: where it is (`SessionStatus.phase`: the slot, the workspace, the agent starting,
// its first words, the checkpoint), then its step's transcript followed live (`useTurn`): what it does, folded into one
// line as an ended turn's is, with the call it waits on under it, and its reply growing as its text deltas arrive, laid
// out as the conversation's agent turn that replaces it once the turn records the reply, so the text stays in place.

type Run = Schemas["RunDetail"];

/** Who answers, and where the turn is. */
function Heading({ doing }: { doing: string }) {
  const copy = useSessionCopy();
  return (
    <span className="flex items-baseline gap-2 text-sm">
      <b className="font-medium">{copy.agent}</b>
      <span className="inline-flex items-center gap-1 self-center text-xs text-muted-foreground">
        <Icon name="agent" />
        {doing}…
      </span>
    </span>
  );
}

/** The turn once its step runs; only background work left, its heading says what it waits for. */
function Streamed({ step, project, doing }: { step: TurnStep; project: string; doing: string }) {
  const { work, cwd } = useTurn(step, false);
  const running = work.background.filter((task) => task.status === "running");
  return (
    <>
      <Heading doing={work.waiting ? `Waiting for ${countTasks(running)}` : doing} />
      <TurnWorkView project={project} step={step} work={work} cwd={cwd} live />
      {work.reply && <Markdown text={work.reply} reading={false} project={project} />}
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
  project: string;
}) {
  const step = turnStep(run, stageId, since);
  const doing = phaseLabel(phase, useSessionCopy().agent);
  return (
    <li aria-live="polite" className="flex max-w-[72ch] flex-col gap-1">
      {step ? <Streamed step={step} project={project} doing={doing} /> : <Heading doing={doing} />}
    </li>
  );
}
