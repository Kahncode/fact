import type { Dispatch, ReactNode, SetStateAction } from "react";

import { useTakeEnding } from "@/api/results-chat-queries";
import { GateAnswerBody, GateAnswerSection } from "@/components/gate-chat/gate-answer";
import { GateButtons, GateRow } from "@/components/gate-chat/gate-buttons";
import { gateAnswerTitle, gateButtons, useGateSend } from "@/components/gate-chat/gate-send";
import { Markdown } from "@/components/markdown";
import type { ChatSource } from "@/components/plan/chat-source";
import { AnswerBody, AnswerButton, AnswerRow, AnswerSection } from "@/components/plan/task-answer";
import { useAnswer } from "@/components/plan/use-answer";
import type { SessionModel } from "@/components/plan/use-session";
import { useStoredAnswer, type AnswerDraft } from "@/components/plan/use-stored-answer";
import { EndingButton } from "@/components/results-chat/ending-button";
import { answerTitle } from "@/lib/answer-words";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import type { GateAnswer } from "@/lib/gate-answer";
import { GATE_NOTE_MAX } from "@/lib/gate-note";
import { answersAlone, type OpenChat } from "@/lib/open-chat";
import { isSettled } from "@/lib/planning-draft";
import { ENDINGS } from "@/lib/results-chat";

// What a chat proposes as an answer (docs/spec/ui-chats.md, An answer), and what sends it: a gate's, through its card's
// routes; a held task's, which releases or drops it; an ending of a chat on results. Alone, it is the panel, and its
// buttons are the chat's main action; with a plan, it is above the plan's tabs and the commit gives it.

export interface AnswerPart {
  /** The panel, when it is all the chat proposes. */
  heading: string;
  body: ReactNode;
  /** Above what the commit writes. */
  withPlan: ReactNode;
  /** What sends it; none once nothing can. */
  buttons: ((size?: "sm") => ReactNode) | undefined;
  /** Its click, as a row of the conversation. */
  row: ReactNode;
  /** Why the commit waits for it; undefined when the proposal holds what the panel shows. */
  commitWhy: string | undefined;
  storing: boolean;
  error: Error | null;
}

/** The person's edits of the answers, by whose they are. */
export type AnswerDrafts = Partial<Record<"gate" | "task", AnswerDraft>>;
export type KeptDrafts = [AnswerDrafts, Dispatch<SetStateAction<AnswerDrafts>>];

interface Answering {
  chat: OpenChat;
  session: SessionModel;
  /** Nothing goes with it: the person sends it. */
  alone: boolean;
  /** The proposal may change now, also while it waits as a draft. */
  editable: boolean;
  /** Why no button may be clicked now. */
  why: string | undefined;
  keep: KeptDrafts;
}

function kept([drafts, setDrafts]: KeptDrafts, whose: keyof AnswerDrafts) {
  return {
    draft: drafts[whose] ?? {},
    onChange: (draft: AnswerDraft) => {
      setDrafts((before) => ({ ...before, [whose]: draft }));
    },
  };
}

type Part = Pick<AnswerPart, "heading" | "body" | "withPlan" | "buttons" | "row">;

/** The answer to the gate the chat is about. */
function useGateAnswer({ chat, session, alone, editable, why, keep }: Answering) {
  const gate = chat.about.subject === "gate" ? chat.about.gate : undefined;
  const request = useGateSend(gate?.gate_run_id ?? "", gate?.gate_id ?? "");
  const answer = chat.proposal?.gate_answer ?? undefined;
  const stored = useStoredAnswer<GateAnswer>({
    runId: session.runId,
    proposal: chat.proposal,
    answer,
    alone,
    editable: session.waiting && !session.stale,
    max: GATE_NOTE_MAX,
    withAnswer: (whole, gate_answer) => ({ ...whole, gate_answer }),
    keep: kept(keep, "gate"),
  });
  if (!gate || !answer) return { stored, part: undefined };
  const open = gate.gate_open && !request.isSuccess;
  const shown = { gate, decision: answer.decision, stored };
  const buttons = (size?: "sm") => (
    <GateButtons
      buttons={gateButtons(gate.human_need, gate, answer.decision)}
      text={stored.instructions}
      why={why}
      request={request}
      size={size}
    />
  );
  const part: Part = {
    heading: gateAnswerTitle(gate.human_need, answer.decision),
    body: <GateAnswerBody {...shown} editable={editable && open} />,
    withPlan: <GateAnswerSection {...shown} editable={editable} />,
    buttons: open ? buttons : undefined,
    row: <GateRow request={request} />,
  };
  return { stored, part };
}

/** The answer for the task the chat is about. */
function useTaskPart(source: ChatSource, { chat, session, alone, editable, why, keep }: Answering) {
  const { project, taskKey } = source;
  const live = session.waiting && !session.stale;
  const stored = useAnswer(
    project,
    taskKey,
    session.runId,
    chat.proposal,
    alone,
    live,
    kept(keep, "task"),
  );
  const answer = chat.proposal?.answer;
  if (!answer) return { stored, part: undefined };
  const { request, instructions } = stored;
  const shown = { answer, stored, editable: editable && !request.isSuccess };
  const part: Part = {
    heading: answerTitle(answer),
    body: <AnswerBody {...shown} />,
    withPlan: <AnswerSection {...shown} />,
    buttons: (size) => (
      <AnswerButton
        answer={answer}
        instructions={instructions}
        why={why}
        request={request}
        size={size}
      />
    ),
    row: <AnswerRow request={request} onRetry={stored.send} />,
  };
  return { stored, part };
}

/** The ending a chat on results proposes; none beside a plan or a `.fact/` change, which is committed first. */
function useEnding({ chat: { about }, session, alone, why }: Answering) {
  const take = useTakeEnding(session.runId);
  const results = about.subject === "results" && alone ? about.results : undefined;
  const offer = results?.offer;
  const part: Part | undefined =
    results && offer
      ? {
          heading: ENDINGS[offer.name].label,
          body: <Markdown text={offer.text} project={results.project} />,
          withPlan: undefined,
          buttons: (size) => <EndingButton offer={offer} why={why} take={take} size={size} />,
          row: undefined,
        }
      : undefined;
  return { error: take.error, part };
}

/** The answer the chat proposes; none while it proposes none. */
export function useAnswerPart(
  source: ChatSource,
  session: SessionModel,
  chat: OpenChat,
  keep: KeptDrafts,
): { answer: AnswerPart | undefined; off: boolean } {
  const { going, waiting, stale, run } = session;
  const working = going && (!waiting || stale);
  const why = working
    ? "The agent is working: wait for the answer"
    : chat.asks
      ? ANSWER_FIRST
      : undefined;
  const alone = answersAlone(chat);
  const editable = going ? waiting && !stale : alone && !isSettled(run);
  const answering = { chat, session, alone, editable, why, keep };
  const gate = useGateAnswer(answering);
  const task = useTaskPart(source, answering);
  const ending = useEnding(answering);
  // a gate's chat answers its task only with a plan that makes it wait
  const part =
    gate.part ?? ending.part ?? (alone && chat.about.subject === "gate" ? undefined : task.part);
  const answer = part && {
    ...part,
    withPlan: (
      <>
        {gate.part?.withPlan}
        {task.part?.withPlan}
      </>
    ),
    commitWhy: gate.stored.commitWhy ?? task.stored.commitWhy,
    storing: gate.stored.storing || task.stored.storing,
    error: ending.error,
  };
  return { answer, off: why !== undefined };
}
