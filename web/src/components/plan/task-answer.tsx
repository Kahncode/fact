import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { ActionRow } from "@/components/plan/action-row";
import { AnswerText } from "@/components/plan/answer-text";
import type { StoredAnswer } from "@/components/plan/use-stored-answer";
import { WhyOff } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { Heading } from "@/components/ui/heading";
import { answerTitle, TASK_WORDS } from "@/lib/answer-words";
import { ANSWER_WORDS } from "@/lib/chat-commit";
import { overLimit } from "@/lib/limits";
import type { TaskAnswer } from "@/lib/proposal";
import type { TaskAnswerRequest } from "@/components/plan/use-answer";
import type { ActionStep } from "@/lib/session-action";

// A chat's answer for its task (docs/spec/planning-sessions.md, An answer; docs/spec/ui-chats.md, An answer): the
// agent proposes Reschedule (with instructions for the task's next run), Done or Drop. The panel shows it and the
// person may edit the instructions (`AnswerBody`); alone, with no plan to commit, one click in the composer sends it
// (`AnswerButton`) through the routes the task's card uses: Done and Reschedule release the hold (`POST .../release`),
// Drop closes the task as not planned (`POST .../drop`, `chat`: its hold and the chat's run refuse nothing). The API
// then settles the chat, which ends its run. The click shows as a row of the conversation (`AnswerRow`). With a plan,
// the answer goes with Commit plan, and its edited instructions are stored in the proposal.

/** What the agent proposes: its instructions, which the person may edit, or what Drop does. */
export function AnswerBody({
  answer,
  stored,
  editable,
}: {
  answer: TaskAnswer;
  stored: StoredAnswer;
  editable: boolean;
}) {
  return answer.action === "drop" ? (
    <p className="text-sm">fact closes the task as not planned.</p>
  ) : (
    <AnswerText
      stored={stored}
      max={LIMITS.ReleaseIn.instructions}
      editable={editable}
      label="Instructions for the next run"
      rows={6}
    />
  );
}

/** The answer above a plan's tabs. */
export function AnswerSection(props: {
  answer: TaskAnswer;
  stored: StoredAnswer;
  editable: boolean;
}) {
  return (
    <section aria-label="Answer" className="flex flex-col gap-2">
      <Heading level="section">{answerTitle(props.answer)}</Heading>
      <AnswerBody {...props} />
    </section>
  );
}

/** The composer's answer, once the agent proposes one with no plan: Reschedule, Done or Drop, at once. */
export function AnswerButton({
  answer,
  instructions,
  why,
  request,
  size,
}: {
  answer: TaskAnswer;
  instructions: string;
  /** Why it is off; undefined when the person may answer. */
  why: string | undefined;
  request: TaskAnswerRequest;
  size?: "sm" | undefined;
}) {
  const { label, icon } = TASK_WORDS[answer.action];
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
        size={size}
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
    label: TASK_WORDS[request.action].step,
    state: state[outcome],
    started_at: new Date(request.at).toISOString(),
    error: request.error?.message ?? null,
  };
  return (
    <ActionRow
      outcome={outcome}
      words={ANSWER_WORDS}
      steps={[step]}
      onRetry={onRetry}
      retrying={request.isPending}
    />
  );
}
