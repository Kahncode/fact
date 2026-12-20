import type { Schemas } from "@/api/client";
import { outputData } from "@/lib/session-outputs";

// A session's action in the conversation (docs/spec/ui-chats.md, Actions in the conversation): Commit plan or Open PR
// with its steps, from the live session (`SessionStatus.action`) or, once the page reloads or the run ended, from the
// run's `action` output, which the workflow records at each change (`fact.core.action_steps`). How it stands is read
// from its steps, and the conversation leaves out fact's own message saying what the row already says.

export type Action = Schemas["ActionProgress"];
export type ActionStep = Schemas["ActionStep"];
export type ActionOutcome = "running" | "failed" | "done";

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];
type Message = Schemas["MessageOut"];

/** The run output holding the last action (`fact.core.action_steps.ACTION_KEY`). */
const ACTION_OUTPUT = "action";

function isAction(value: unknown): value is Action {
  if (typeof value !== "object" || value === null) return false;
  const action = value as Record<string, unknown>;
  return (
    typeof action.label === "string" &&
    typeof action.started_at === "string" &&
    Array.isArray(action.steps)
  );
}

/** The session's last action: the live one, else the one its run recorded; none before the first. */
export function lastAction(live: Session | undefined, run: Run | undefined): Action | undefined {
  if (live?.action) return live.action;
  const stored = outputData(run, ACTION_OUTPUT);
  return isAction(stored) ? stored : undefined;
}

/**
 * Running until it ended; failed when a step failed or it ended before its last step (an error between two steps);
 * else done.
 */
export function actionOutcome(action: Action): ActionOutcome {
  const steps = action.steps ?? [];
  if (steps.some((step) => step.state === "failed")) return "failed";
  if (!action.ended_at) return "running";
  return steps.some((step) => step.state === "pending" || step.state === "running")
    ? "failed"
    : "done";
}

/** Why the action failed: its failed step's error, else the session's. */
export function actionError(action: Action, commitError?: string | null): string | undefined {
  return (
    (action.steps ?? []).find((step) => step.state === "failed")?.error ?? commitError ?? undefined
  );
}

/** fact's own message saying how the action ended (`fact.sdk.interactive`, `fact.sdk.planning`). */
function saysTheAction(message: Message, label: string): boolean {
  if (message.author_type !== "fact") return false;
  const body = message.body;
  return (
    body.startsWith(`${label} failed:`) ||
    body.startsWith("Committed the plan.") ||
    body.startsWith("Opened the PR:")
  );
}

/**
 * The conversation's messages without fact's own about the action: its row says it. Only the run's own since the
 * action started (every one of the run's while no action is recorded: a commit refused before its first step).
 */
export function withoutActionMessages(
  messages: readonly Message[],
  run: Run | undefined,
  action: Action | undefined,
  label: string,
): Message[] {
  const since = action ? Date.parse(action.started_at) : -Infinity;
  return messages.filter(
    (message) =>
      !(
        message.run_id === run?.id &&
        Date.parse(message.at) >= since &&
        saysTheAction(message, label)
      ),
  );
}
