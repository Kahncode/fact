import type { ReactNode } from "react";

import { ActionRow } from "@/components/plan/action-row";
import type { TimedRow } from "@/components/plan/conversation";
import type { SessionModel } from "@/components/plan/use-session";
import { actionError, actionOutcome, lastAction } from "@/lib/session-action";

// The session's action in its conversation (docs/spec/ui-chats.md, Actions in the conversation): its row at the time
// it started, running, failed or done, from the live session or its run's record; and a failure no step recorded (the
// API refused the click, or the commit stopped before its first step) as a failed row at the end. Try again shows while
// the session holds the failure, and retries the same commit.

/** What the session's action row offers and shows, by variant. */
export interface ActionOptions {
  /** Try again: the same commit, while the session holds its failure (`commit_error`). */
  onRetry?: () => void;
  retrying?: boolean;
  /** Why the API refused the last click: the action never started. */
  refused?: string | undefined;
  /** What a passed step made, under it, by its id (Commit plan's `tasks`). */
  detail?: Partial<Record<string, ReactNode>>;
  /** Whether a done action keeps its row: an AI edit's becomes the PR's card instead. */
  keepDone?: boolean;
}

/** The action's rows: its own at its start, and a failure no step records (a refusal) at the end. */
export function useActionRows(model: SessionModel, options: ActionOptions) {
  const { live, run } = model;
  const action = lastAction(live, run);
  const outcome = action && actionOutcome(action);
  const failure = live?.commit_error ?? undefined;
  const retry =
    failure !== undefined || options.refused !== undefined ? options.onRetry : undefined;
  const rows: TimedRow[] =
    action && outcome && (outcome !== "done" || options.keepDone !== false)
      ? [
          {
            at: action.started_at,
            key: "action",
            node: (
              <ActionRow
                outcome={outcome}
                steps={action.steps ?? []}
                error={actionError(action, failure)}
                onRetry={outcome === "failed" ? retry : undefined}
                retrying={options.retrying}
                detail={options.detail}
              />
            ),
          },
        ]
      : [];
  const unsaid = options.refused ?? (outcome === "failed" ? undefined : failure);
  const refused = unsaid !== undefined && live?.state !== "committing" && (
    <ActionRow
      outcome="failed"
      steps={[]}
      error={unsaid}
      onRetry={retry}
      retrying={options.retrying}
    />
  );
  return { action, rows, refused };
}
