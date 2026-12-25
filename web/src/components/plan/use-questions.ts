import { useEffect, useRef, useState } from "react";

import { everyRecommendation, type ChatQuestion, type QuestionAnswer } from "@/lib/chat-questions";

// The person's way through what the agent asks (docs/spec/ui-chats.md, Questions): one question at a time, what they
// answered so far, and the last answer sending them all. The words in the message field belong to the question shown:
// they go with the option picked, and come back with Back, or when the answers are refused.

/** What a composer needs to ask: the open questions, and what sends their answers. */
export interface Asking {
  questions: readonly ChatQuestion[];
  /** An ended chat's conversation is being read: `questions` may lack what it holds, so nothing is sent without them. */
  reading?: boolean;
  /** The answers are being sent, or were: the card is hidden, its answers kept in case they are refused. */
  sent: boolean;
  /** The last send was refused: the words that went with it come back to the field. */
  refused: boolean;
  onAnswer: (answers: QuestionAnswer[]) => void;
}

export function useQuestions(
  asking: Asking | undefined,
  words: string,
  setWords: (text: string) => void,
) {
  const questions = asking?.questions;
  const [asked, setAsked] = useState(questions);
  const [at, setAt] = useState(0);
  const [given, setGiven] = useState<readonly QuestionAnswer[]>([]);
  if (asked !== questions) {
    // the agent asks something else (the same questions read again are the same list): start over
    setAsked(questions);
    setAt(0);
    setGiven([]);
  }
  const question = asked === questions && !asking?.sent ? questions?.[at] : undefined;
  // the words the field held when the answers went: a refused send puts them back, before any typed since, once the
  // card returns with the same questions
  const went = useRef<{ questions: readonly ChatQuestion[]; words: string }>(undefined);
  const wasSent = useRef(false);
  const sent = asking?.sent ?? false;
  const refused = asking?.refused ?? false;
  useEffect(() => {
    if (wasSent.current && !sent) {
      const back = went.current;
      went.current = undefined;
      if (refused && back?.words && back.questions === questions) {
        setWords([back.words, words].filter(Boolean).join("\n"));
      }
    }
    wasSent.current = sent;
  });
  if (!asking || !questions || !question) return undefined;

  const answers = questions.map(
    (each, index) => given[index] ?? { question: each.text, chosen: [], words: "" },
  );
  const chosen = answers[at]?.chosen ?? [];
  const keep = (answer: Partial<QuestionAnswer>) => {
    const next = answers.map((each, index) => (index === at ? { ...each, ...answer } : each));
    setGiven(next);
    return next;
  };
  const show = (index: number, all: readonly QuestionAnswer[]) => {
    setAt(index);
    setWords(all[index]?.words ?? "");
  };
  const send = (all: QuestionAnswer[]) => {
    went.current = { questions, words: all[at]?.words ?? "" };
    setWords("");
    asking.onAnswer(all);
  };
  const answer = (picked: string[], said: string) => {
    const all = keep({ chosen: picked, words: said.trim() });
    if (at + 1 < questions.length) show(at + 1, all);
    else send(all);
  };
  const every = everyRecommendation(questions);
  return {
    question,
    at,
    of: questions.length,
    chosen,
    last: at + 1 === questions.length,
    /** Next (Send on the last) may go: something is picked or written. */
    answered: chosen.length > 0 || words.trim() !== "",
    /** Pick an option: the answer, or one more of a question that takes several. */
    pick: (label: string) => {
      if (!question.several) answer([label], words);
      else {
        const labels = (question.options ?? []).map((option) => option.label);
        keep({
          chosen: labels.filter((each) => chosen.includes(each) !== (each === label)),
        });
      }
    },
    /** Answer the question shown with what is picked (of one that takes several) and written. */
    next: () => {
      answer(question.several ? chosen : [], words);
    },
    skip: () => {
      answer([], "");
    },
    back: () => {
      show(at - 1, keep({ words: words.trim() }));
    },
    takeAll:
      every &&
      (() => {
        const all = every.map((each, index) =>
          index === at ? { ...each, words: words.trim() } : each,
        );
        setGiven(all);
        send(all);
      }),
  };
}

export type Questions = NonNullable<ReturnType<typeof useQuestions>>;
