import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { ActionRow } from "@/components/plan/action-row";
import { WhyOff } from "@/components/plan/session-actions";
import { NextRunInstructions } from "@/components/tasks/next-run-instructions";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Heading } from "@/components/ui/heading";
import type { IconName } from "@/lib/icons";
import { overLimit } from "@/lib/limits";
import type { AnswerAction, TaskAnswer } from "@/lib/proposal";
import type { TaskAnswerRequest } from "@/components/plan/use-answer";
import type { ActionStep } from "@/lib/session-action";
import { SessionVariantContext } from "@/lib/session-variant";

// A chat's answer for its task (docs/spec/planning-sessions.md, An answer; docs/spec/ui-chats.md, The composer): the
// planner proposes Reschedule (with instructions for the task's next run), Done or Drop. The panel shows it and the
// person edits the instructions (`AnswerSection`); alone, with no plan to commit, one click in the composer sends it
// (`AnswerButton`) through the routes the task's card uses: Done and Reschedule release the hold (`POST .../release`),
// Drop closes the task as not planned (`POST .../drop`, `chat`: its hold and the chat's run refuse nothing). The API
// then settles the chat, which ends its run. The click shows as a row of the conversation (`AnswerRow`). With a plan,
// the answer goes with Commit plan, and its edited instructions are stored in the proposal.

const ANSWER_LABELS: Record<AnswerAction, { label: string; icon: IconName; step: string }> = {
  reschedule: { label: "Reschedule", icon: "retry", step: "Reschedule the task" },
  done: { label: "Done", icon: "done", step: "Mark the task done" },
  drop: { label: "Drop", icon: "drop", step: "Drop the task" },
};

/** The panel's answer: what the planner proposes, its instructions editable but for Drop. */
export function AnswerSection({
  answer,
  instructions,
  editable,
  error,
  onChange,
  onDone,
}: {
  answer: TaskAnswer;
  /** The instructions as the person left them. */
  instructions: string;
  editable: boolean;
  /** Why the edited instructions could not be stored in the plan. */
  error?: Error | null;
  onChange: (instructions: string) => void;
  /** The field lost focus: an answer that goes with the plan stores them then. */
  onDone?: () => void;
}) {
  return (
    <section aria-label="Answer" className="flex flex-col gap-2" onBlur={onDone}>
      <Heading level="section">Answer: {ANSWER_LABELS[answer.action].label}</Heading>
      {answer.action !== "drop" &&
        (editable ? (
          <NextRunInstructions
            value={instructions}
            max={LIMITS.ReleaseIn.instructions}
            onChange={onChange}
          />
        ) : (
          instructions && <p className="text-sm whitespace-pre-wrap">{instructions}</p>
        ))}
      {error && (
        <Callout tone="error" role="alert">
          Could not store the edit: {error.message}
        </Callout>
      )}
    </section>
  );
}

/** The composer's answer, once the planner proposes one with no plan: Reschedule, Done or Drop, at once. */
export function AnswerButton({
  answer,
  instructions,
  why,
  request,
}: {
  answer: TaskAnswer;
  instructions: string;
  /** Why it is off; undefined when the person may answer. */
  why: string | undefined;
  request: TaskAnswerRequest;
}) {
  const { label, icon } = ANSWER_LABELS[answer.action];
  const off =
    why ??
    (overLimit(instructions, LIMITS.ReleaseIn.instructions)
      ? "The instructions are too long"
      : undefined);
  return (
    <WhyOff why={off}>
      <Button
        writes
        type="button"
        variant={answer.action === "drop" ? "destructive" : "default"}
        disabled={off !== undefined || request.isSuccess}
        pending={request.isPending}
        onClick={() => {
          request.send({ ...answer, instructions });
        }}
      >
        <Icon name={icon} />
        {label}
      </Button>
    </WhyOff>
  );
}

/** The answer as a row of the conversation: sending, failed with Try again, or given. */
export function AnswerRow({
  request,
  onRetry,
}: {
  request: TaskAnswerRequest;
  onRetry: () => void;
}) {
  if (request.isIdle || request.action === undefined) return null;
  const outcome = request.isPending ? "running" : request.error ? "failed" : "done";
  const state = { running: "running", failed: "failed", done: "passed" } as const;
  const step: ActionStep = {
    step_id: "answer",
    label: ANSWER_LABELS[request.action].step,
    state: state[outcome],
    started_at: new Date(request.at).toISOString(),
    error: request.error?.message ?? null,
  };
  return (
    // its heading in an answer's words: sending, not sent, answered
    <SessionVariantContext value="gate">
      <ActionRow outcome={outcome} steps={[step]} onRetry={onRetry} retrying={request.isPending} />
    </SessionVariantContext>
  );
}
