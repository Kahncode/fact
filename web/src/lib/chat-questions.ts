import type { Schemas } from "@/api/client";

// What the agent asks in a chat, and the person's answers (docs/spec/planning-sessions.md, What the agent asks;
// `fact.core.chat_questions`), as data: the questions open now, the recommended answers, and whether two sets of
// answers are the same.

export type ChatQuestion = Schemas["ChatQuestion"];
export type QuestionOption = Schemas["ChatQuestionOption"];
/** `chosen`: the labels picked; `words`: in the person's own words. Neither: the question was skipped. */
export type QuestionAnswer = Required<Schemas["QuestionAnswer"]>;
type Message = Schemas["MessageOut"];

/** Why the chat's main button (Commit plan, Open PR, its answer) is off while the agent waits for an answer. */
export const ANSWER_FIRST = "The agent asked a question: answer it first";

const NONE: readonly ChatQuestion[] = [];

/**
 * The questions a conversation left open, for a chat whose run ended (a live one's are its session's): the agent's last
 * ones, unless a person wrote since. A command the agent ran by itself (`/compact`) closes none.
 */
export function openQuestions(messages: readonly Message[]): readonly ChatQuestion[] {
  let command = false;
  for (const message of messages.toReversed()) {
    if (message.author_type === "person") {
      if (!command) return NONE;
      command = false;
    } else if (message.source === "command") command = true;
    else if (message.questions.length > 0) return message.questions;
  }
  return NONE;
}

/** The labels the agent recommends for a question. */
function recommended(question: ChatQuestion): string[] {
  return (question.options ?? []).filter((each) => each.recommended).map((each) => each.label);
}

/** Every question answered with its recommendation; none when there is one question, or one without any. */
export function everyRecommendation(
  questions: readonly ChatQuestion[],
): QuestionAnswer[] | undefined {
  if (questions.length < 2) return undefined;
  const answers = questions.map((question) => ({
    question: question.text,
    chosen: recommended(question),
    words: "",
  }));
  return answers.every((answer) => answer.chosen.length > 0) ? answers : undefined;
}

/** An option as an answer to a run's question says it, on one line: its label, then what it means. */
export function optionText({ label, meaning }: Pick<QuestionOption, "label" | "meaning">): string {
  return [label, meaning]
    .map((each) => each.trim())
    .filter(Boolean)
    .join(": ");
}

/** A run's question whole, for an agent that reads it: its options numbered under it, the recommended one marked. */
export function askedText(question: string, options: readonly QuestionOption[]): string {
  const listed = options.map(({ label, meaning, recommended: pick }, index) => {
    const marked = pick ? `${label} (recommended)` : label;
    return `${String(index + 1)}. ${optionText({ label: marked, meaning })}`;
  });
  return [question, listed.join("\n")].filter(Boolean).join("\n\n");
}

/** An answer in one text, "" when its question was skipped. */
export function answerText({ chosen = [], words }: Schemas["QuestionAnswer"]): string {
  return [chosen.join("; "), words.trim()].filter(Boolean).join("\n");
}

/** Whether a message holds these answers: how a sent message finds itself in the conversation. */
export function sameAnswers(
  a: readonly Schemas["QuestionAnswer"][] = [],
  b: readonly Schemas["QuestionAnswer"][] = [],
): boolean {
  return (
    a.length === b.length &&
    a.every(
      (each, index) =>
        each.question === b[index]?.question && answerText(each) === answerText(b[index]),
    )
  );
}
